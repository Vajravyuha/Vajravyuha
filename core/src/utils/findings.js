// Shared validation for the additive Atlas findings array.
// Used by the Atlas client (sanitizing scan responses), the SQLite store
// (parsing the stored JSON), and the API serializers.
const SEVERITIES = Object.freeze(['CRITICAL', 'HIGH', 'MEDIUM', 'LOW', 'UNKNOWN']);
const SEVERITY_RANK = Object.freeze({ CRITICAL: 4, HIGH: 3, MEDIUM: 2, LOW: 1, UNKNOWN: 0 });
const MAX_FINDINGS = 10;
const MAX_FIELD_LENGTH = 200;

// Trim, strip control characters, and bound the length of one finding string.
function cleanString(value) {
  if (typeof value !== 'string') return '';
  // eslint-disable-next-line no-control-regex
  return value.replace(/[\u0000-\u001F\u007F]/g, '').trim().slice(0, MAX_FIELD_LENGTH);
}

// Normalize a severity to the known enum, defaulting to UNKNOWN.
function cleanSeverity(value) {
  const severity = cleanString(String(value == null ? '' : value)).toUpperCase();
  return SEVERITIES.includes(severity) ? severity : 'UNKNOWN';
}

// Validate and bound an array of findings from any source.
// Returns [] for anything that is not an array; drops malformed entries;
// keeps at most MAX_FINDINGS, most severe first.
function normalizeFindings(value) {
  if (!Array.isArray(value)) return [];
  const findings = [];
  for (const item of value) {
    if (!item || typeof item !== 'object' || Array.isArray(item)) continue;
    const finding = {
      id: cleanString(item.id),
      package: cleanString(item.package),
      severity: cleanSeverity(item.severity),
      fixedVersion: cleanString(item.fixedVersion)
    };
    if (!finding.id && !finding.package) continue; // nothing useful to show
    findings.push(finding);
  }
  findings.sort((a, b) => (SEVERITY_RANK[b.severity] - SEVERITY_RANK[a.severity])
    || a.id.localeCompare(b.id)
    || a.package.localeCompare(b.package));
  return findings.slice(0, MAX_FINDINGS);
}

// Parse the JSON text stored on a deployment row into a findings array, or null when absent.
function parseFindings(stored) {
  if (stored == null || stored === '') return null;
  try {
    const parsed = JSON.parse(stored);
    return normalizeFindings(parsed);
  } catch {
    return null;
  }
}

// Serialize findings for storage. Always writes a JSON array, never null bytes.
function serializeFindings(findings) {
  return JSON.stringify(normalizeFindings(findings));
}

module.exports = { normalizeFindings, parseFindings, serializeFindings, SEVERITIES, MAX_FINDINGS };
