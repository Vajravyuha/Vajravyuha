package com.vajravyuha.atlas;

import java.util.List;

public class ScanResponse {

    private String deployId;
    private String appName;
    private String environment;
    private String status;

    private int criticalCount;
    private int highCount;
    private int mediumCount;
    private int lowCount;

    private String message;
    private final List<Finding> findings;

    public ScanResponse(
            String deployId,
            String appName,
            String environment,
            String status,
            int criticalCount,
            int highCount,
            int mediumCount,
            int lowCount,
            String message) {
        this(deployId, appName, environment, status, criticalCount, highCount, mediumCount, lowCount, message, List.of());
    }

    public ScanResponse(
            String deployId,
            String appName,
            String environment,
            String status,
            int criticalCount,
            int highCount,
            int mediumCount,
            int lowCount,
            String message,
            List<Finding> findings) {

        this.deployId = deployId;
        this.appName = appName;
        this.environment = environment;
        this.status = status;
        this.criticalCount = criticalCount;
        this.highCount = highCount;
        this.mediumCount = mediumCount;
        this.lowCount = lowCount;
        this.message = message;
        this.findings = findings == null ? List.of() : List.copyOf(findings);
    }

    public String getDeployId() {
        return deployId;
    }

    public String getAppName() {
        return appName;
    }

    public String getEnvironment() {
        return environment;
    }

    public String getStatus() {
        return status;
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

    public String getMessage() {
        return message;
    }

    public List<Finding> getFindings() {
        return findings;
    }
}