// Base URL of the Archiva API, read from VITE_API_URL at build time (see .env.example).
// `??` and not `||`: an explicit empty string is valid and means same-origin requests.
export const API_BASE_URL: string = (import.meta.env.VITE_API_URL ?? 'http://localhost:8000').replace(/\/+$/, '');
