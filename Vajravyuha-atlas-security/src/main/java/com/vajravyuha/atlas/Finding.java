package com.vajravyuha.atlas;

// One vulnerability finding reported by Trivy, limited to what a UI needs.
public class Finding {

    private final String id;
    private final String pkg;
    private final String severity;
    private final String fixedVersion;

    public Finding(String id, String pkg, String severity, String fixedVersion) {
        this.id = id == null ? "" : id;
        this.pkg = pkg == null ? "" : pkg;
        this.severity = severity == null ? "UNKNOWN" : severity;
        this.fixedVersion = fixedVersion == null ? "" : fixedVersion;
    }

    public String getId() {
        return id;
    }

    public String getPackage() {
        return pkg;
    }

    public String getSeverity() {
        return severity;
    }

    public String getFixedVersion() {
        return fixedVersion;
    }
}
