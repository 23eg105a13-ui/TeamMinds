import React, { useState, useEffect, useRef } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import {
    Bug, Play, Sparkles, RefreshCw, Layout, History,
    Github, Settings, ChevronRight, AlertCircle, Info, CheckCircle2,
    Upload, X
} from 'lucide-react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import axios from 'axios';
import { useAuth } from '../context/AuthContext';
import { Button, GlassCard } from '../components/ui/Core';
import CodeEditor from '../components/CodeEditor';
import Terminal, { LogEntry } from '../components/Terminal';
import { ReviewResponse, Severity } from '../types/index';

import { API_BASE } from '../config';

const LANGUAGE_TEMPLATES: Record<string, string> = {
    python: "def main():\n    print('Hello, CodeWorks!')\n\nif __name__ == '__main__':\n    main()",
    javascript: "function main() {\n    console.log('Hello, CodeWorks!');\n}\n\nmain();"
};

const STDIN_PATTERN = /(\binput\s*\(|sys\.stdin|readline\s*\(|fs\.readFileSync\s*\(\s*0\b)/;

const detectCodeLanguage = (src: string): 'python' | 'javascript' | null => {
    const looksPython =
        /^\s*def\s+\w+\s*\([^)]*\)\s*:/m.test(src) ||
        /^\s*elif\b.*:/m.test(src) ||
        /\bfor\s+\w+\s+in\s+range\s*\(/.test(src) ||
        /^\s*if\s+__name__\s*==\s*['"]__main__['"]\s*:/m.test(src) ||
        /\bprint\s*\([^)]*\bend\s*=/.test(src) ||
        (/\b(int|float)\s*\(\s*input\s*\(/.test(src) && !/\b(const|let|var|function)\b/.test(src));

    const looksJs =
        /\bconsole\.(log|error|warn)\s*\(/.test(src) ||
        /^\s*(const|let|var)\s+\w+\s*=/m.test(src) ||
        /^\s*function\s+\w*\s*\([^)]*\)\s*\{/m.test(src) ||
        /\brequire\s*\(\s*['"]/.test(src) ||
        /=>\s*\{/.test(src);

    if (looksPython && !looksJs) return 'python';
    if (looksJs && !looksPython) return 'javascript';
    return null;
};

const Dashboard = () => {
    const { logout } = useAuth();
    const navigate = useNavigate();
    const [searchParams] = useSearchParams();
    const urlCode = searchParams.get('code');
    const urlLang = searchParams.get('lang');

    const [language, setLanguage] = useState(urlLang || 'python');
    const [code, setCode] = useState<string>(urlCode || LANGUAGE_TEMPLATES[urlLang || 'python'] || LANGUAGE_TEMPLATES['python']!);
    const [loading, setLoading] = useState(false);
    const [logs, setLogs] = useState<LogEntry[]>([]);
    const [results, setResults] = useState<ReviewResponse | null>(null);
    const [translating, setTranslating] = useState(false);
    const [stdin, setStdin] = useState('');
    const [showInputModal, setShowInputModal] = useState(false);
    const [inputModalPrompt, setInputModalPrompt] = useState('Your code reads from standard input. Enter values below (one per line) or upload a text file.');
    const [running, setRunning] = useState(false);
    const [runtimes, setRuntimes] = useState<Record<string, boolean> | null>(null);
    const fileInputRef = useRef<HTMLInputElement | null>(null);
    const lastLoggedLang = useRef<string | null>(urlCode ? (urlLang || 'python') : null);
    const prevLangRef = useRef<string>(urlLang || 'python');
    const skipNextLangEffect = useRef(false);
    const translateRequestId = useRef(0);

    useEffect(() => {
        axios.get(`${API_BASE}/execute/runtimes`)
            .then((res) => setRuntimes(res.data?.runtimes || null))
            .catch(() => setRuntimes(null));
    }, []);

    const addLog = (text: string, type: LogEntry['type'] = 'info') => {
        setLogs(prev => [...prev, { text, type }]);
    };

    useEffect(() => {
        if (skipNextLangEffect.current) {
            skipNextLangEffect.current = false;
            prevLangRef.current = language;
            lastLoggedLang.current = language;
            return;
        }
        // Skip template/translation overwrite on initial mount when code was restored via ?code=
        if (lastLoggedLang.current === language && urlCode && code === urlCode) {
            prevLangRef.current = language;
            return;
        }
        const fromLanguage = prevLangRef.current;
        prevLangRef.current = language;

        // Recognition of BOTH new and old placeholders/templates
        const legacyPlaceholders = ["# Paste your code here", "CodeWorks Ready", "Hello, CodeWorks"];
        const isPlaceholder = legacyPlaceholders.some(p => code.includes(p)) ||
            Object.values(LANGUAGE_TEMPLATES).some(t => code.trim() === t.trim());

        if (isPlaceholder || !code.trim()) {
            setCode(LANGUAGE_TEMPLATES[language] || "");
            if (lastLoggedLang.current !== language) {
                lastLoggedLang.current = language;
                addLog(`Switched to ${language} template.`, 'info');
            }
        } else if (!loading) {
            lastLoggedLang.current = language;
            handleTranslate(fromLanguage, language);
        }
    }, [language]);

    const handleTranslate = async (fromLang: string, targetLang: string) => {
        if (!code.trim()) return;
        const reqId = ++translateRequestId.current;
        setTranslating(true);
        addLog(`Translating logic to ${targetLang}...`, 'info');
        try {
            const res = await axios.post(`${API_BASE}/translate`, {
                code,
                from_lang: fromLang || "auto",
                to_lang: targetLang
            });
            if (reqId === translateRequestId.current && res.data.translated_code) {
                setCode(res.data.translated_code);
                addLog("Code translated successfully.", 'success');
            }
        } catch (err: any) {
            if (reqId === translateRequestId.current) {
                addLog("Translation failed. Keeping original code.", 'error');
            }
        } finally {
            if (reqId === translateRequestId.current) {
                setTranslating(false);
            }
        }
    };

    const resolveEffectiveLanguage = (): string => {
        const detected = detectCodeLanguage(code);
        if (detected && detected !== language) {
            skipNextLangEffect.current = true;
            setLanguage(detected);
            addLog(`Detected ${detected === 'python' ? 'Python' : 'JavaScript'} code — switched language automatically.`, 'info');
            return detected;
        }
        return language;
    };

    const handleReview = async () => {
        const activeLang = resolveEffectiveLanguage();
        setLoading(true);
        addLog(`Analyzing ${activeLang} code...`, 'info');
        try {
            const res = await axios.post(`${API_BASE}/review`, { code, language: activeLang });
            setResults(res.data);
            const totalIssues =
                (res.data.critical_issues?.length || 0) +
                (res.data.high_issues?.length || 0) +
                (res.data.medium_issues?.length || 0) +
                (res.data.low_issues?.length || 0);
            addLog(
                totalIssues > 0
                    ? `AI Review completed. Found ${totalIssues} issue(s) mapped to severity.`
                    : "AI Review completed. No issues detected.",
                'success'
            );
        } catch (err: any) {
            addLog(`Error: ${err?.response?.data?.detail || err.message}`, 'error');
        } finally {
            setLoading(false);
        }
    };

    const executeWithStdin = async (stdinValue: string, langOverride?: string) => {
        const activeLang = langOverride || language;
        setRunning(true);
        addLog("> Starting execution process...", 'info');
        try {
            const res = await axios.post(`${API_BASE}/execute`, { code, language: activeLang, stdin: stdinValue });
            if (res.data.output) addLog(res.data.output, 'default');
            if (res.data.error) addLog(res.data.error, 'error');
            addLog(`Exited with status: ${res.data.status}`, res.data.status === 'success' ? 'success' : 'error');

            if (res.data.status === 'error' && !stdinValue.trim() && String(res.data.error || '').includes('EOFError')) {
                setInputModalPrompt('Execution hit EOFError waiting for input(). Enter or upload your input values below and run again.');
                setShowInputModal(true);
            }
        } catch (err: any) {
            addLog(`Execution failed: ${err.message}`, 'error');
        } finally {
            setRunning(false);
        }
    };

    const handleRun = async () => {
        const activeLang = resolveEffectiveLanguage();
        if (!stdin.trim() && STDIN_PATTERN.test(code)) {
            setInputModalPrompt('This program reads from standard input. Enter values below (one per line) or upload a text file.');
            setShowInputModal(true);
            return;
        }
        await executeWithStdin(stdin, activeLang);
    };

    const handleUploadInputFile = (e: React.ChangeEvent<HTMLInputElement>) => {
        const file = e.target.files?.[0];
        if (!file) return;
        const reader = new FileReader();
        reader.onload = () => {
            const content = typeof reader.result === 'string' ? reader.result : '';
            setStdin(content);
            addLog(`Loaded program input from "${file.name}".`, 'info');
        };
        reader.readAsText(file);
        e.target.value = '';
    };

    return (
        <div className="h-screen bg-slate-50 flex flex-col">
            {/* Header */}
            <header className="h-16 bg-white border-b border-[var(--border)] flex items-center justify-between px-8 shrink-0 z-10">
                <div className="flex items-center space-x-4">
                    <span className="text-xl font-bold gradient-text">Dashboard</span>
                    <div className="h-4 w-px bg-slate-200"></div>
                    <div className="flex items-center gap-2">
                        <select
                            value={language}
                            onChange={(e) => setLanguage(e.target.value)}
                            className="bg-slate-100 border-none text-sm font-semibold rounded-lg px-3 py-1.5 focus:ring-2 focus:ring-indigo-500 outline-none"
                        >
                            {[
                                { value: 'python', label: 'Python' },
                                { value: 'javascript', label: 'JavaScript' },
                            ].map((opt) => (
                                <option key={opt.value} value={opt.value}>
                                    {opt.label}{runtimes && runtimes[opt.value] === false ? ' (AI only — compiler missing)' : ''}
                                </option>
                            ))}
                        </select>
                        {runtimes && runtimes[language] === false && (
                            <span className="text-[11px] font-semibold text-amber-600 bg-amber-50 border border-amber-200 px-2 py-0.5 rounded-md whitespace-nowrap">
                                Run unavailable locally
                            </span>
                        )}
                        {translating && <RefreshCw className="w-4 h-4 animate-spin text-indigo-500" />}
                    </div>
                </div>
                <div className="flex items-center space-x-3 shrink-0">
                    <Button variant="secondary" onClick={handleRun} disabled={running} className="flex items-center gap-2 whitespace-nowrap">
                        {running ? <RefreshCw className="w-4 h-4 animate-spin" /> : <Play className="w-4 h-4" />}
                        {running ? "Running..." : "Run"}
                    </Button>
                    <Button onClick={handleReview} disabled={loading || translating} className="flex items-center gap-2 whitespace-nowrap shadow-lg shadow-indigo-500/20">
                        {loading ? <RefreshCw className="w-4 h-4 animate-spin" /> : <Sparkles className="w-4 h-4" />}
                        Analyze Code
                    </Button>
                    <Button
                        variant="secondary"
                        className="bg-emerald-50 text-emerald-600 border-emerald-100 hover:bg-emerald-100 whitespace-nowrap"
                        onClick={() => {
                            const activeLang = resolveEffectiveLanguage();
                            navigate(`/comparison?code=${encodeURIComponent(code)}&lang=${encodeURIComponent(activeLang)}`);
                        }}
                    >
                        Optimize with AI
                    </Button>
                    <div className="h-6 w-px bg-slate-200 mx-1"></div>
                    <Button
                        variant="secondary"
                        onClick={() => {
                            logout();
                            window.location.href = '/login';
                        }}
                        className="text-slate-500 hover:text-red-500 hover:bg-red-50 hover:border-red-100"
                    >
                        Logout
                    </Button>
                </div>
            </header>

            <main className="flex-1 flex overflow-hidden">
                {/* Left Panel: Editor, Stdin & Terminal */}
                <div className="flex-1 flex flex-col min-w-0 border-r border-[var(--border)]">
                    <div className="flex-1 bg-white p-4">
                        <CodeEditor code={code} setCode={(c) => setCode(c || "")} language={language} />
                    </div>
                    <div className="bg-slate-900 border-t border-slate-700 px-4 py-2 flex items-center gap-3 shrink-0">
                        <label htmlFor="program-stdin" className="text-[11px] font-bold uppercase tracking-wider text-slate-400 whitespace-nowrap">
                            Program Input (stdin)
                        </label>
                        <textarea
                            id="program-stdin"
                            rows={1}
                            value={stdin}
                            onChange={(e) => setStdin(e.target.value)}
                            placeholder="Enter input values (one per line) or upload a .txt file..."
                            className="flex-1 bg-slate-800 border border-slate-700 rounded-md px-3 py-1.5 text-xs font-mono text-slate-200 placeholder-slate-500 focus:border-indigo-500 outline-none resize-y min-h-[30px] max-h-[80px]"
                        />
                        <input
                            ref={fileInputRef}
                            type="file"
                            accept=".txt,.csv,.in,.dat,text/*"
                            onChange={handleUploadInputFile}
                            className="hidden"
                        />
                        <button
                            type="button"
                            onClick={() => fileInputRef.current?.click()}
                            className="px-2.5 py-1.5 rounded-md bg-slate-800 hover:bg-slate-700 border border-slate-700 text-[11px] font-semibold text-slate-300 flex items-center gap-1.5 whitespace-nowrap transition-colors"
                            title="Upload input values from a text file"
                        >
                            <Upload className="w-3.5 h-3.5 text-indigo-400" /> Upload
                        </button>
                        {stdin && (
                            <button
                                type="button"
                                onClick={() => setStdin('')}
                                className="p-1.5 rounded-md bg-slate-800 hover:bg-slate-700 border border-slate-700 text-slate-400 hover:text-rose-400 transition-colors"
                                title="Clear input"
                            >
                                <X className="w-3.5 h-3.5" />
                            </button>
                        )}
                    </div>
                    <div className="h-[230px] shrink-0 flex">
                        <Terminal logs={logs} />
                    </div>
                </div>

                {/* Right Panel: Analysis Results */}
                <div className="w-[450px] bg-slate-50 flex flex-col overflow-y-auto p-6 custom-scrollbar">
                    <h2 className="text-lg font-bold mb-6 flex items-center gap-2">
                        <AlertCircle className="w-5 h-5 text-indigo-600" /> Analysis Results
                    </h2>

                    {!results ? (
                        <div className="flex-1 flex flex-col items-center justify-center opacity-40 text-center px-10">
                            <Bug className="w-16 h-16 mb-4 text-slate-400" />
                            <p className="text-sm font-medium">Ready for deep analysis. Click "Analyze Code" to generate issues.</p>
                        </div>
                    ) : (
                        <div className="space-y-6">
                            {/* Score Cards */}
                            <div className="grid grid-cols-2 gap-4">
                                <ScoreCard label="Confidence" val={results.confidence_score * 100} color="indigo" />
                                <ScoreCard label="Quality" val={results.quality_score * 100} color="emerald" />
                            </div>

                            {/* Complexity Metrics (New 3.1) */}
                            <div className="grid grid-cols-2 gap-4">
                                <MetricBox small label="Time" val={results.time_complexity || "O(N)"} icon={Play} color="indigo" />
                                <MetricBox small label="Space" val={results.space_complexity || "O(1)"} icon={Layout} color="accent" />
                            </div>

                            {/* Resource Impact (New 3.1) */}
                            <GlassCard className="bg-slate-900 border-slate-800 text-white py-4">
                                <div className="flex justify-between items-center">
                                    <div className="flex items-center gap-2">
                                        <div className="w-2 h-2 rounded-full bg-emerald-500 animate-pulse"></div>
                                        <span className="text-[10px] font-bold uppercase tracking-widest text-slate-400">Resource impact</span>
                                    </div>
                                    <span className="text-xs font-bold text-emerald-400">{results.resource_impact || "Low Consumption"}</span>
                                </div>
                            </GlassCard>

                            {/* Improvement Summary */}
                            <GlassCard className="bg-white/80 border-indigo-100">
                                <h4 className="text-xs font-bold uppercase tracking-wider text-indigo-500 mb-2">Summary</h4>
                                <p className="text-sm text-slate-700 leading-relaxed font-medium">{results.improvement_summary}</p>
                            </GlassCard>

                            {/* Similar Challenges (New 3.1) */}
                            {results.suggested_challenges && results.suggested_challenges.length > 0 && (
                                <div className="space-y-3">
                                    <h4 className="text-xs font-bold uppercase tracking-wider text-slate-400 flex items-center gap-2 px-1">
                                        <Settings className="w-3 h-3" /> Practice Similar Problems
                                    </h4>
                                    {results.suggested_challenges.map((ch, idx) => (
                                        <a
                                            key={idx}
                                            href={ch.link}
                                            target="_blank"
                                            rel="noreferrer"
                                            className="block p-3 bg-white border border-slate-200 rounded-xl hover:border-indigo-500 transition-colors group"
                                        >
                                            <div className="flex justify-between items-center">
                                                <div className="flex flex-col gap-1">
                                                    <span className="text-sm font-bold text-slate-700 group-hover:text-indigo-600 transition-colors">{ch.name}</span>
                                                    {ch.platform && (
                                                        <span className="text-[10px] font-bold text-slate-400 bg-slate-50 px-2 py-0.5 rounded-md self-start border border-slate-100 uppercase tracking-tighter">
                                                            {ch.platform}
                                                        </span>
                                                    )}
                                                </div>
                                                <ChevronRight className="w-4 h-4 text-slate-300 group-hover:text-indigo-500" />
                                            </div>
                                        </a>
                                    ))}
                                </div>
                            )}

                            {/* Issues List */}
                            <div className="space-y-3">
                                {results.critical_issues.map((i: string, k: number) => <IssueCard key={k} issue={i} severity="critical" />)}
                                {results.high_issues.map((i: string, k: number) => <IssueCard key={k} issue={i} severity="high" />)}
                                {results.medium_issues.map((i: string, k: number) => <IssueCard key={k} issue={i} severity="medium" />)}
                                {results.low_issues.map((i: string, k: number) => <IssueCard key={k} issue={i} severity="low" />)}
                                {results.critical_issues.length + results.high_issues.length + results.medium_issues.length + results.low_issues.length === 0 && (
                                    <div className="p-4 rounded-xl border border-emerald-200 bg-emerald-50 text-emerald-700 text-xs font-semibold flex items-center gap-2">
                                        <CheckCircle2 className="w-4 h-4 shrink-0" />
                                        No issues detected — code looks clean.
                                    </div>
                                )}
                            </div>
                        </div>
                    )}
                </div>
            </main>

            {/* Interactive Input Modal */}
            <AnimatePresence>
                {showInputModal && (
                    <motion.div
                        initial={{ opacity: 0 }}
                        animate={{ opacity: 1 }}
                        exit={{ opacity: 0 }}
                        className="fixed inset-0 z-50 bg-slate-900/50 backdrop-blur-sm flex items-center justify-center p-4"
                    >
                        <motion.div
                            initial={{ scale: 0.96, opacity: 0 }}
                            animate={{ scale: 1, opacity: 1 }}
                            exit={{ scale: 0.96, opacity: 0 }}
                            className="w-full max-w-lg bg-white rounded-2xl border border-slate-200 shadow-2xl p-6"
                        >
                            <div className="flex items-center justify-between mb-3">
                                <h3 className="text-base font-bold text-slate-900">Enter Program Input (stdin)</h3>
                                <button
                                    type="button"
                                    onClick={() => setShowInputModal(false)}
                                    className="text-slate-400 hover:text-slate-600 p-1 rounded-lg"
                                >
                                    <X className="w-4 h-4" />
                                </button>
                            </div>
                            <p className="text-xs text-slate-500 mb-4">{inputModalPrompt}</p>

                            <textarea
                                autoFocus
                                rows={5}
                                value={stdin}
                                onChange={(e) => setStdin(e.target.value)}
                                placeholder={"Example:\n17\n(put each input value on a new line)"}
                                className="w-full bg-slate-50 border border-slate-200 rounded-xl p-3 text-sm font-mono text-slate-800 focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/20 outline-none mb-4"
                            />

                            <div className="flex flex-wrap items-center justify-between gap-3">
                                <button
                                    type="button"
                                    onClick={() => fileInputRef.current?.click()}
                                    className="px-3 py-2 rounded-xl bg-slate-100 hover:bg-slate-200 text-xs font-semibold text-slate-700 flex items-center gap-1.5 transition-colors"
                                >
                                    <Upload className="w-4 h-4 text-indigo-600" /> Upload Input File
                                </button>

                                <div className="flex items-center gap-2">
                                    <Button
                                        variant="secondary"
                                        onClick={async () => {
                                            setShowInputModal(false);
                                            await executeWithStdin('');
                                        }}
                                    >
                                        Run Empty
                                    </Button>
                                    <Button
                                        onClick={async () => {
                                            setShowInputModal(false);
                                            await executeWithStdin(stdin);
                                        }}
                                        className="flex items-center gap-2"
                                    >
                                        <Play className="w-4 h-4" /> Run with Input
                                    </Button>
                                </div>
                            </div>
                        </motion.div>
                    </motion.div>
                )}
            </AnimatePresence>
        </div>
    );
};

// Internal Components
const ScoreCard = ({ label, val, color }: { label: string, val: number, color: string }) => (
    <GlassCard className="bg-white border-slate-200 py-4 text-center">
        <div className="text-2xl font-extrabold text-slate-800">{val.toFixed(0)}%</div>
        <div className={`text-[10px] uppercase font-bold text-${color}-500`}>{label}</div>
    </GlassCard>
);

const MetricBox = ({ label, val, icon: Icon, color, small = false }: any) => (
    <div className={`rounded-xl bg-white border border-slate-100 flex items-center justify-between ${small ? 'p-3' : 'p-5'}`}>
        <div>
            <div className={`${small ? 'text-lg' : 'text-2xl'} font-black text-slate-800 tracking-tighter`}>{val}</div>
            <div className="text-[10px] font-bold text-slate-400 uppercase tracking-widest">{label}</div>
        </div>
        <div className={`w-8 h-8 rounded-lg bg-slate-50 flex items-center justify-center text-[var(--${color})]`}>
            <Icon className="w-4 h-4" />
        </div>
    </div>
);

const IssueCard = ({ issue, severity }: { issue: string, severity: Severity }) => {
    const config: Record<Severity, any> = {
        critical: { icon: AlertCircle, color: 'var(--highlight)', bg: 'rgba(249,115,22,0.05)' },
        high: { icon: Info, color: 'var(--accent)', bg: 'rgba(59,130,246,0.05)' },
        medium: { icon: Bug, color: 'var(--primary)', bg: 'rgba(79,70,229,0.05)' },
        low: { icon: CheckCircle2, color: 'var(--text-muted)', bg: 'rgba(148,163,184,0.05)' }
    };
    const { icon: Icon, color, bg } = config[severity];

    return (
        <motion.div initial={{ opacity: 0, x: 20 }} animate={{ opacity: 1, x: 0 }}>
            <div className="p-4 rounded-xl flex gap-4 items-start border border-slate-200 bg-white hover:border-[var(--primary)] transition-colors shadow-sm">
                <div className="w-8 h-8 rounded-lg shrink-0 flex items-center justify-center" style={{ backgroundColor: bg }}>
                    <Icon className="w-4 h-4" style={{ color: color }} />
                </div>
                <div className="flex-1">
                    <div className="flex justify-between mb-1">
                        <span className="text-[10px] font-bold uppercase tracking-tighter" style={{ color: color }}>{severity}</span>
                    </div>
                    <p className="text-xs text-slate-700 leading-relaxed">{issue}</p>
                </div>
            </div>
        </motion.div>
    );
};

export default Dashboard;
