package com.vajravyuha.atlas;

// Deployment gate: decides PASSED vs BLOCKED from the critical vulnerability
// count and the configured tolerance (atlas.security.max-critical-vulnerabilities).
//
// The default tolerance is 0 -- a scan with zero CRITICAL findings passes, any
// CRITICAL blocks. Raising the tolerance is an explicit risk-acceptance
// decision made by the operator; it is never inferred. When a scan passes with
// criticalCount > 0 (i.e. inside a deliberately raised tolerance) the message
// says so plainly instead of implying the image is clean.
final class ScanGate {

    private ScanGate() {
    }

    static String statusFor(int criticalCount, int maxCritical) {
        return criticalCount > maxCritical ? "BLOCKED" : "PASSED";
    }

    static String messageFor(int criticalCount, int maxCritical) {
        if (criticalCount > maxCritical) {
            return "Deployment blocked due to critical vulnerabilities";
        }
        if (criticalCount > 0) {
            return "Accepted with risk: " + criticalCount
                    + " critical vulnerabilities within the configured tolerance of "
                    + maxCritical;
        }
        return "No critical vulnerabilities detected";
    }
}
