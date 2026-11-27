const rawApiUrl = ((import.meta as any).env?.VITE_API_URL || "").trim().replace(/\/+$/, "");
const isProd = Boolean((import.meta as any).env?.PROD);
const fallbackBase = isProd ? "https://teamminds-z31x.onrender.com/api" : "/api";

export const API_BASE = rawApiUrl
    ? (rawApiUrl.endsWith("/api") ? rawApiUrl : `${rawApiUrl}/api`)
    : fallbackBase;
