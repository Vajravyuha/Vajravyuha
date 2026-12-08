package com.vajravyuha.atlas;

import java.util.List;

public class ScanResult {

    private final int criticalCount;
    private final int highCount;
    private final int mediumCount;
    private final int lowCount;
    private final List<Finding> findings;

    public ScanResult(
            int criticalCount,
            int highCount,
            int mediumCount,
            int lowCount) {
        this(criticalCount, highCount, mediumCount, lowCount, List.of());
    }

    public ScanResult(
            int criticalCount,
            int highCount,
            int mediumCount,
            int lowCount,
            List<Finding> findings) {

        this.criticalCount = criticalCount;
        this.highCount = highCount;
        this.mediumCount = mediumCount;
        this.lowCount = lowCount;
        this.findings = findings == null ? List.of() : List.copyOf(findings);
    }

    public int getCriticalCount() {
        return criticalCount;
    }

    public int getHighCount() {
        return highCount;
    }

    public int getMediumCount() {
        return mediumCount;
    }

    public int getLowCount() {
        return lowCount;
    }

    public List<Finding> getFindings() {
        return findings;
    }
}