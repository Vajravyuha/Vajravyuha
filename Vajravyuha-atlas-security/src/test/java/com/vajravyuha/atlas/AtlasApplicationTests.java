package com.vajravyuha.atlas;

import org.junit.jupiter.api.Test;
import org.springframework.http.ResponseEntity;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.when;

class AtlasApplicationTests {

    @Test
    void criticalVulnerabilityShouldBlockDeployment() {
        assertEquals("BLOCKED", ScanGate.statusFor(1, 0));
    }

    @Test
    void zeroCriticalVulnerabilitiesShouldPassDeployment() {
        assertEquals("PASSED", ScanGate.statusFor(0, 0));
    }

    @Test
    void criticalInsideConfiguredToleranceShouldPassButSaySo() {
        assertEquals("PASSED", ScanGate.statusFor(10, 10));
        assertEquals("BLOCKED", ScanGate.statusFor(11, 10));
        assertEquals("PASSED", ScanGate.statusFor(9, 10));
        assertEquals(
                "Accepted with risk: 3 critical vulnerabilities within the configured tolerance of 10",
                ScanGate.messageFor(3, 10));
        assertEquals(
                "No critical vulnerabilities detected",
                ScanGate.messageFor(0, 10));
        assertEquals(
                "Deployment blocked due to critical vulnerabilities",
                ScanGate.messageFor(11, 10));
    }

    @Test
    void trivyArgsPinDefaultGateFlags() {
        java.util.List<String> args =
                AtlasScanService.trivyImageArgs("trivy", "img:tag", "", true);
        org.junit.jupiter.api.Assertions.assertTrue(args.contains("--ignore-unfixed"));
        org.junit.jupiter.api.Assertions.assertFalse(args.contains("--ignorefile"));
        org.junit.jupiter.api.Assertions.assertEquals(
                java.util.List.of("trivy", "image", "--scanners", "vuln",
                        "--format", "json", "--timeout", "2m",
                        "--ignore-unfixed", "img:tag"),
                args);
    }

    @Test
    void trivyArgsAddIgnoreFileWhenConfigured() {
        java.util.List<String> args =
                AtlasScanService.trivyImageArgs("trivy", "img:tag",
                        "/etc/atlas/.trivyignore", true);
        int fileIdx = args.indexOf("--ignorefile");
        org.junit.jupiter.api.Assertions.assertEquals(
                "/etc/atlas/.trivyignore", args.get(fileIdx + 1));
        org.junit.jupiter.api.Assertions.assertEquals("img:tag", args.get(args.size() - 1));
    }

    @Test
    void trivyArgsCanDisableIgnoreUnfixed() {
        java.util.List<String> args =
                AtlasScanService.trivyImageArgs("trivy", "img:tag", "", false);
        org.junit.jupiter.api.Assertions.assertFalse(args.contains("--ignore-unfixed"));
    }

    @Test
    void controllerHonorsRaisedToleranceField() throws Exception {
        ScanService scanService = mock(ScanService.class);
        AtlasStatusController controller =
                new AtlasStatusController(scanService);
        java.lang.reflect.Field field = AtlasStatusController.class
                .getDeclaredField("maxCriticalVulnerabilities");
        field.setAccessible(true);
        field.setInt(controller, 10);

        when(scanService.scanImage(
                "dep_tol", "test-app", "production", "test-image:latest"))
                .thenReturn(new ScanResult(5, 2, 3, 4));

        ScanRequest request = new ScanRequest();
        request.setDeployId("dep_tol");
        request.setAppName("test-app");
        request.setEnvironment("production");
        request.setImage("test-image:latest");
        request.setCommitSha("a1b2c3d");
        request.setRequestedBy("core");

        ResponseEntity<ScanResponse> response = controller.scanImage(request);

        assertEquals("PASSED", response.getBody().getStatus());
        org.junit.jupiter.api.Assertions.assertTrue(
                response.getBody().getMessage().startsWith("Accepted with risk: 5"));
    }

    @Test
    void controllerShouldBlockDeploymentWithCriticalVulnerability() {
        ScanService scanService = mock(ScanService.class);
        AtlasStatusController controller =
                new AtlasStatusController(scanService);

        ScanResult scanResult = new ScanResult(1, 2, 3, 4);

        when(scanService.scanImage(
                "dep_test_critical",
                "test-app",
                "production",
                "test-image:latest"
        )).thenReturn(scanResult);

        ScanRequest request = new ScanRequest();
        request.setDeployId("dep_test_critical");
        request.setAppName("test-app");
        request.setEnvironment("production");
        request.setImage("test-image:latest");
        request.setCommitSha("a1b2c3d");
        request.setRequestedBy("core");

        ResponseEntity<ScanResponse> response = controller.scanImage(request);

        assertEquals(200, response.getStatusCode().value());
        assertEquals("BLOCKED", response.getBody().getStatus());
        assertEquals(1, response.getBody().getCriticalCount());
    }
}
// Tests for the additive findings array on scan responses.
class FindingsTests {

    @Test
    void scanResultExposesFindings() {
        java.util.List<Finding> findings = java.util.List.of(
                new Finding("CVE-2024-0001", "openssl", "CRITICAL", "3.0.13"));
        ScanResult result = new ScanResult(1, 2, 3, 4, findings);
        assertEquals(1, result.getFindings().size());
        assertEquals("CVE-2024-0001", result.getFindings().get(0).getId());
        assertEquals("openssl", result.getFindings().get(0).getPackage());
        assertEquals("CRITICAL", result.getFindings().get(0).getSeverity());
        assertEquals("3.0.13", result.getFindings().get(0).getFixedVersion());
    }

    @Test
    void scanResultKeepsLegacyConstructor() {
        ScanResult result = new ScanResult(1, 2, 3, 4);
        assertEquals(java.util.List.of(), result.getFindings());
    }

    @Test
    void controllerPassesFindingsThroughToResponse() {
        ScanService scanService = mock(ScanService.class);
        AtlasStatusController controller = new AtlasStatusController(scanService);

        java.util.List<Finding> findings = java.util.List.of(
                new Finding("CVE-2024-0002", "zlib", "CRITICAL", "1.3.1"));
        when(scanService.scanImage(
                "dep_findings", "app", "production", "img:tag"))
                .thenReturn(new ScanResult(1, 0, 0, 0, findings));

        ScanRequest request = new ScanRequest();
        request.setDeployId("dep_findings");
        request.setAppName("app");
        request.setEnvironment("production");
        request.setImage("img:tag");
        request.setCommitSha("a1b2c3d");
        request.setRequestedBy("core");

        ScanResponse body = controller.scanImage(request).getBody();
        assertEquals(1, body.getFindings().size());
        assertEquals("zlib", body.getFindings().get(0).getPackage());
    }

    @Test
    void extractFindingsReturnsAtMostTenMostSevereFirst() throws Exception {
        com.fasterxml.jackson.databind.ObjectMapper mapper = new com.fasterxml.jackson.databind.ObjectMapper();
        StringBuilder vulnerabilities = new StringBuilder();
        // 12 LOW findings then 3 CRITICAL findings; expect the CRITICALs first and exactly 10 results.
        for (int i = 0; i < 12; i++) {
            if (vulnerabilities.length() > 0) vulnerabilities.append(',');
            vulnerabilities.append("{\"VulnerabilityID\":\"CVE-LOW-").append(String.format("%02d", i))
                    .append("\",\"PkgName\":\"lowpkg").append(i)
                    .append("\",\"Severity\":\"LOW\",\"FixedVersion\":\"1.0\"}");
        }
        for (int i = 0; i < 3; i++) {
            vulnerabilities.append(",{\"VulnerabilityID\":\"CVE-CRIT-").append(i)
                    .append("\",\"PkgName\":\"critpkg").append(i)
                    .append("\",\"Severity\":\"CRITICAL\",\"FixedVersion\":\"9.9\"}");
        }
        String json = "{\"Results\":[{\"Vulnerabilities\":[" + vulnerabilities + "]}]}";
        com.fasterxml.jackson.databind.JsonNode report = mapper.readTree(json);

        java.util.List<Finding> findings = AtlasScanService.extractFindings(report);
        assertEquals(10, findings.size());
        assertEquals("CRITICAL", findings.get(0).getSeverity());
        assertEquals("CRITICAL", findings.get(1).getSeverity());
        assertEquals("CRITICAL", findings.get(2).getSeverity());
    }

    @Test
    void extractFindingsHandlesMissingFields() throws Exception {
        com.fasterxml.jackson.databind.ObjectMapper mapper = new com.fasterxml.jackson.databind.ObjectMapper();
        String json = "{\"Results\":[{\"Vulnerabilities\":[{\"Severity\":\"HIGH\"}]}]}";
        com.fasterxml.jackson.databind.JsonNode report = mapper.readTree(json);
        java.util.List<Finding> findings = AtlasScanService.extractFindings(report);
        assertEquals(1, findings.size());
        assertEquals("", findings.get(0).getId());
        assertEquals("", findings.get(0).getPackage());
        assertEquals("", findings.get(0).getFixedVersion());
    }
}
