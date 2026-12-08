package com.vajravyuha.atlas;

import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.PathVariable;
import jakarta.validation.Valid;

import java.util.Map;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.beans.factory.annotation.Value;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;


@RestController
public class AtlasStatusController {
    private static final Logger logger =
            LoggerFactory.getLogger(AtlasStatusController.class);

    private final ScanService scanService;

    // Maximum number of CRITICAL vulnerabilities tolerated for a PASSED verdict.
    // Default 0 (current behaviour: any CRITICAL blocks). Raise only as an
    // explicit, documented risk-acceptance decision.
    @Value("${atlas.security.max-critical-vulnerabilities:0}")
    private int maxCriticalVulnerabilities;

    public AtlasStatusController(ScanService scanService){
        this.scanService=scanService;
    }

    @GetMapping("/atlas/status")
    public Map<String, String> getStatus() {
        return Map.of(
            "service", "Atlas",
            "status", "running"
        );
    }
    @GetMapping("/atlas/greet")
    public String greet(@RequestParam(defaultValue ="nonsense") String name){
        return "hello,"+name+"!welcome to atlas";
    }
    @GetMapping("/atlas/apps/{appname}")
    public String getApp(@PathVariable String appname) {
        return "requested application :"+appname;
    }
    @GetMapping("/atlas/apps")
    public String getAppByName(@RequestParam String name) {
        return "requested applicatin :"+name;
    }
    @GetMapping("/atlas/search")
    public String searchapp(@RequestParam(required = false) String name,@RequestParam(defaultValue="dev") String environment) {
        return "Application "+name+"environment"+environment;
    }
    @PostMapping("/atlas/scan")
    public ResponseEntity<ScanResponse> scanApplication(@Valid @RequestBody ScanRequest request) {

    String environment = request.getEnvironment();

    if (environment == null || environment.isBlank()) {
        environment = "development";
    }

    ScanResult result = scanService.scanApplication(
            request.getAppName(),
            environment
    );

    int criticalCount = result.getCriticalCount();
    int highCount = result.getHighCount();
    int mediumCount = result.getMediumCount();
    int lowCount = result.getLowCount();

    String status = ScanGate.statusFor(criticalCount, maxCriticalVulnerabilities);
    String message = ScanGate.messageFor(criticalCount, maxCriticalVulnerabilities);

    if (criticalCount > maxCriticalVulnerabilities) {
        logger.warn("Scan for {} in {} BLOCKED: {} critical vulnerabilities exceed tolerance {}",
                request.getAppName(), environment, criticalCount, maxCriticalVulnerabilities);
    } else if (criticalCount > 0) {
        logger.warn("Scan for {} in {} PASSED with tolerated risk: {} critical vulnerabilities (tolerance {})",
                request.getAppName(), environment, criticalCount, maxCriticalVulnerabilities);
    }

    ScanResponse response = new ScanResponse(
            request.getDeployId(),
            request.getAppName(),
            environment,
            status,
            criticalCount,
            highCount,
            mediumCount,
            lowCount,
            message,
            result.getFindings()
        );
    return ResponseEntity.ok(response);
    }
    @PostMapping("/api/v1/scans")
    public ResponseEntity<ScanResponse> scanImage(@Valid @RequestBody ScanRequest request) {

    String environment = request.getEnvironment();

    if (environment == null || environment.isBlank()) {
        environment = "development";
    }

    ScanResult result = scanService.scanImage(
        request.getDeployId(),
        request.getAppName(),
        environment,
        request.getImage()
    );

    int criticalCount = result.getCriticalCount();
    int highCount = result.getHighCount();
    int mediumCount = result.getMediumCount();
    int lowCount = result.getLowCount();

    String status = ScanGate.statusFor(criticalCount, maxCriticalVulnerabilities);
    String message = ScanGate.messageFor(criticalCount, maxCriticalVulnerabilities);

    if (criticalCount > maxCriticalVulnerabilities) {
        logger.warn("Scan for {} in {} BLOCKED: {} critical vulnerabilities exceed tolerance {}",
                request.getAppName(), environment, criticalCount, maxCriticalVulnerabilities);
    } else if (criticalCount > 0) {
        logger.warn("Scan for {} in {} PASSED with tolerated risk: {} critical vulnerabilities (tolerance {})",
                request.getAppName(), environment, criticalCount, maxCriticalVulnerabilities);
    }

    ScanResponse response = new ScanResponse(
            request.getDeployId(),
            request.getAppName(),
            environment,
            status,
            criticalCount,
            highCount,
            mediumCount,
            lowCount,
            message,
            result.getFindings()
        );

        return ResponseEntity.ok(response);
    }
}