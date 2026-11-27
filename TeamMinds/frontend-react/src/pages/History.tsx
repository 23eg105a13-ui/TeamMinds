import React, { useEffect, useState } from 'react';
import { motion } from 'framer-motion';
import { Clock, FileCode, Search, Filter, RefreshCw, Star } from 'lucide-react';
import axios from 'axios';
import { GlassCard } from '../components/ui/Core';
import { HistoryItem } from '../types/index';

import { API_BASE } from '../config';

const HistoryPage = () => {
    const [history, setHistory] = useState<HistoryItem[]>([]);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState<string | null>(null);
    const [searchQuery, setSearchQuery] = useState('');
    const [typeFilter, setTypeFilter] = useState<string>('ALL');

    useEffect(() => {
        const fetchHistory = async () => {
            try {
                const res = await axios.get(`${API_BASE}/history`);
                setHistory(Array.isArray(res.data) ? res.data : []);
            } catch (err: any) {
                setError(err?.response?.data?.detail || "Failed to load analysis history.");
            } finally {
                setLoading(false);
            }
        };
        fetchHistory();
    }, []);

    const cycleFilter = () => {
        const order = ['ALL', 'Review', 'Rewrite', 'Optimization'];
        const nextIdx = (order.indexOf(typeFilter) + 1) % order.length;
        setTypeFilter(order[nextIdx]);
    };

    const filteredHistory = history.filter((item) => {
        const matchesType = typeFilter === 'ALL' || item.analysis_type.toLowerCase() === typeFilter.toLowerCase();
        const q = searchQuery.trim().toLowerCase();
        const matchesSearch =
            !q ||
            item.filename.toLowerCase().includes(q) ||
            item.summary.toLowerCase().includes(q) ||
            item.analysis_type.toLowerCase().includes(q);
        return matchesType && matchesSearch;
    });

    const formatTimestamp = (ts: string) => {
        const date = new Date(ts);
        return Number.isNaN(date.getTime()) ? ts : date.toLocaleString();
    };

    return (
        <div className="min-h-screen bg-slate-50 p-12">
            <div className="max-w-6xl mx-auto">
                <header className="flex justify-between items-end mb-12">
                    <div>
                        <h1 className="text-4xl font-black text-slate-900 tracking-tighter mb-2 italic">Analysis History</h1>
                        <p className="text-slate-500 font-semibold uppercase text-xs tracking-widest">A permanent record of your project quality</p>
                    </div>
                    <div className="flex gap-3">
                        <div className="relative">
                            <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-slate-400" />
                            <input
                                placeholder="Search history..."
                                value={searchQuery}
                                onChange={(e) => setSearchQuery(e.target.value)}
                                className="bg-white border border-slate-200 rounded-xl py-2 pl-10 pr-4 text-sm font-medium outline-none focus:border-indigo-500"
                            />
                        </div>
                        <button
                            onClick={cycleFilter}
                            title={`Filter: ${typeFilter}`}
                            className="px-3 py-2 bg-white border border-slate-200 rounded-xl hover:bg-slate-50 flex items-center gap-2 text-xs font-bold text-slate-600"
                        >
                            <Filter className="w-4 h-4 text-slate-500" />
                            <span>{typeFilter}</span>
                        </button>
                    </div>
                </header>

                {loading ? (
                    <div className="flex items-center justify-center py-20 text-slate-500 gap-2 text-sm font-semibold">
                        <RefreshCw className="w-4 h-4 animate-spin text-indigo-600" /> Loading history...
                    </div>
                ) : error ? (
                    <div className="p-4 rounded-xl bg-rose-50 border border-rose-200 text-rose-600 text-sm font-semibold">
                        {error}
                    </div>
                ) : filteredHistory.length === 0 ? (
                    <div className="text-center py-20 text-slate-400 text-sm font-medium">
                        No analysis records found. Run an analysis from the Dashboard to see it here.
                    </div>
                ) : (
                    <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
                        {filteredHistory.map((item, i) => (
                            <motion.div
                                key={item.id}
                                initial={{ opacity: 0, y: 20 }}
                                animate={{ opacity: 1, y: 0 }}
                                transition={{ delay: i * 0.03 }}
                            >
                                <GlassCard hover className="bg-white border-slate-200/60 p-0 overflow-hidden flex flex-col group">
                                    <div className="p-6 flex-1 flex flex-col">
                                        <div className="flex justify-between items-start mb-4">
                                            <div className="flex items-center gap-3">
                                                <div className="w-12 h-12 rounded-2xl bg-indigo-50 flex items-center justify-center text-indigo-600 group-hover:scale-110 transition-transform">
                                                    <FileCode className="w-6 h-6" />
                                                </div>
                                                <div>
                                                    <h3 className="font-bold text-slate-800 text-lg">{item.filename}</h3>
                                                    <div className="flex items-center gap-2 text-[10px] font-bold text-slate-400 uppercase">
                                                        <Clock className="w-3 h-3" /> {formatTimestamp(item.timestamp)}
                                                    </div>
                                                </div>
                                            </div>
                                            <div className="flex flex-col items-end">
                                                <span className="text-2xl font-black text-indigo-600 tracking-tighter">
                                                    {`${(item.confidence_score * 100).toFixed(0)}%`}
                                                </span>
                                                <span className="text-[10px] font-bold text-slate-300 uppercase">Confidence</span>
                                            </div>
                                        </div>

                                        <p className="text-xs text-slate-600 mb-4 line-clamp-2">{item.summary}</p>

                                        <div className="flex items-center gap-4 text-xs font-bold text-slate-500 mt-auto">
                                            <div className="px-3 py-1 bg-slate-50 rounded-full border border-slate-100">{item.analysis_type}</div>
                                            <div className="flex items-center gap-1">
                                                <Star className="w-3 h-3 fill-amber-400 text-amber-400" />
                                                <span>Record #{item.id}</span>
                                            </div>
                                        </div>
                                    </div>
                                </GlassCard>
                            </motion.div>
                        ))}
                    </div>
                )}
            </div>
        </div>
    );
};

export default HistoryPage;
