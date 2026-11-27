const rawApiUrl = ((import.meta as any).env?.VITE_API_URL || "").trim().replace(/\/+$/, "");

export const API_BASE = rawApiUrl
    ? (rawApiUrl.endsWith("/api") ? rawApiUrl : `${rawApiUrl}/api`)
    : "/api";
