export const WEB_URL = (process.env.WF_WEB_URL || 'https://localhost:3000').replace(/\/$/, '');
export const API_URL = (process.env.WF_API_URL || 'https://localhost:8000').replace(/\/$/, '');
export const REFRESH_COOKIE = '__Host-wf_refresh';
export const PASSWORD = 'SecurePass123!';
// Must be listed in auth-service ADMIN_EMAILS (host stack and compose dev: demo@wildframe.com).
export const ADMIN_EMAIL = process.env.WF_ADMIN_EMAIL || 'demo@wildframe.com';
export const ADMIN_PASSWORD = process.env.WF_ADMIN_PASSWORD || PASSWORD;
export const RUN_ID = process.env.WF_RUN_ID || Math.random().toString(36).slice(2, 10);
