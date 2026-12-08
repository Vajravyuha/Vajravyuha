export const REPO_PATTERN = /^https:\/\/github\.com\/[\w.-]+\/[\w.-]+(\.git)?$/;
export const APP_PATTERN = /^[a-z0-9-]{2,40}$/;

export function repoError(value) {
  if (!value.trim()) return 'Repository URL is required.';
  if (!REPO_PATTERN.test(value.trim())) return 'Use https://github.com/owner/repo.';
  return '';
}

export function appError(value) {
  if (!value) return 'Application name is required.';
  if (!APP_PATTERN.test(value)) return 'Use 2–40 lowercase letters, numbers, or hyphens.';
  return '';
}

export function repoName(url) {
  const match = url.trim().match(/^https:\/\/github\.com\/[\w.-]+\/([\w.-]+?)(?:\.git)?$/);
  return match ? match[1].toLowerCase().replace(/[^a-z0-9-]/g, '-').slice(0, 40) : '';
}

export function repoOwnerRepo(value) {
  const match = String(value || '').trim().match(/^https:\/\/github\.com\/([\w.-]+)\/([\w.-]+?)(?:\.git)?$/);
  return match ? { owner: match[1], repo: match[2] } : null;
}

export function healthPathError(value) {
  const path = String(value || '').trim();
  if (!path) return '';
  if (path.length > 200) return 'Keep the health path under 200 characters.';
  if (!path.startsWith('/')) return 'Health path must start with /.';
  if (path.includes('?') || path.includes('#')) return 'No query or fragment — path only.';
  if (path.includes('..')) return 'Path must not contain “..”.';
  return '';
}

export function portError(value) {
  const raw = String(value || '').trim();
  if (!raw) return '';
  if (!/^\d+$/.test(raw)) return 'Port must be a whole number.';
  const port = Number(raw);
  if (!Number.isInteger(port) || port < 1 || port > 65535) return 'Port must be between 1 and 65535.';
  return '';
}
