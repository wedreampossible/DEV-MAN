//! Capability readiness engine. Pure and deterministic: no IO, IPC or storage.
//!
//! Detection is evidence, not certification. Results are advisory and never
//! replace the manual decisions recorded by the Project Builder.
use std::collections::BTreeMap;

#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord)]
pub enum Assessment {
    SupportedByEvidence,
    PossiblySupported,
    NeedsValidation,
    Unknown,
    Missing,
    Incompatible,
}

impl Assessment {
    pub fn as_str(self) -> &'static str {
        match self {
            Self::SupportedByEvidence => "SUPPORTED_BY_EVIDENCE",
            Self::PossiblySupported => "POSSIBLY_SUPPORTED",
            Self::NeedsValidation => "NEEDS_VALIDATION",
            Self::Unknown => "UNKNOWN",
            Self::Missing => "MISSING_OR_NOT_DETECTED",
            Self::Incompatible => "INCOMPATIBLE",
        }
    }
}

/// Action plan category for Alpha 0.5 Intelligent Action Plan Engine.
#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord)]
pub enum ActionCategory {
    ReadyToContinue,
    Verify,
    Identify,
    Acquire,
    Configure,
    Test,
    Blocked,
}

impl ActionCategory {
    pub fn as_str(self) -> &'static str {
        match self {
            Self::ReadyToContinue => "READY_TO_CONTINUE",
            Self::Verify => "VERIFY",
            Self::Identify => "IDENTIFY",
            Self::Acquire => "ACQUIRE",
            Self::Configure => "CONFIGURE",
            Self::Test => "TEST",
            Self::Blocked => "BLOCKED",
        }
    }
}

/// Priority of an action item.
#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord)]
pub enum ActionPriority {
    Critical, // Blocking essential requirement
    High,     // Unverified essential requirement
    Medium,   // Optional requirement or configuration
    Low,      // Verification of ready-to-continue item
}

impl ActionPriority {
    pub fn as_str(self) -> &'static str {
        match self {
            Self::Critical => "CRITICAL",
            Self::High => "HIGH",
            Self::Medium => "MEDIUM",
            Self::Low => "LOW",
        }
    }
}

/// Intelligent action item generated from requirement assessment.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ActionItem {
    pub id: String,
    pub requirement_id: String,
    pub title: String,
    pub explanation: String,
    pub priority: ActionPriority,
    pub category: ActionCategory,
    pub prerequisites: Vec<String>,
    pub evidence_available: Vec<String>,
    pub missing_evidence: Vec<String>,
    pub validation_procedure: Vec<String>,
    pub expected_result: String,
    pub builder_task_key: Option<String>,
}

/// Validation procedure and expected outcome for a requirement.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ValidationProcedure {
    pub requirement_key: String,
    pub steps: Vec<String>,
    pub expected_result: String,
}

/// Deterministic validation procedures for standard project requirements.
pub fn get_validation_procedure(req_key: &str) -> ValidationProcedure {
    match req_key {
        "microphone" => ValidationProcedure {
            requirement_key: req_key.into(),
            steps: vec![
                "Connect the microphone to an available USB or audio interface port.".into(),
                "Confirm the host OS audio subsystem detects an input device.".into(),
                "Open your recording or testing application (e.g. OBS, Audacity).".into(),
                "Record a 10-second test sample with expected speech levels.".into(),
                "Play back the sample to check for clipping, noise, or dropouts.".into(),
            ],
            expected_result: "Clear speech recorded without audible distortion, ground hum, or missing channels.".into(),
        },
        "camera" => ValidationProcedure {
            requirement_key: req_key.into(),
            steps: vec![
                "Connect camera or video capture card via USB or PCIe.".into(),
                "Verify OS driver or v4l2 video loopback device node exists.".into(),
                "Open camera preview tool or OBS video capture source.".into(),
                "Confirm resolution, frame rate, and sensor focus match requirements.".into(),
            ],
            expected_result: "Stable live video feed at intended resolution without frame stuttering or unexpected latency.".into(),
        },
        "gpu" | "accelerator" => ValidationProcedure {
            requirement_key: req_key.into(),
            steps: vec![
                "Confirm GPU hardware and kernel driver are recognized by the system.".into(),
                "Check compute runtime availability (e.g. CUDA, ROCm, Vulkan, OpenCL).".into(),
                "Run a minimal compute or graphics diagnostic test under load.".into(),
                "Monitor operating temperatures and power delivery under load.".into(),
            ],
            expected_result: "GPU executes compute kernels or hardware encoding without kernel panics or thermal throttling.".into(),
        },
        "platform-tools" => ValidationProcedure {
            requirement_key: req_key.into(),
            steps: vec![
                "Connect the target mobile/embedded device using a data-capable cable.".into(),
                "Enable developer options and USB debugging on the target device.".into(),
                "Authorize the computer's RSA host fingerprint on the device prompt.".into(),
                "Run 'adb devices' in a terminal and confirm status is 'device' (not 'unauthorized').".into(),
            ],
            expected_result: "Device responds with a valid device ID over adb shell without connection drops.".into(),
        },
        "recording-software" => ValidationProcedure {
            requirement_key: req_key.into(),
            steps: vec![
                "Launch recording software (e.g. OBS Studio, Audacity).".into(),
                "Set output canvas, bitrate, audio sample rate, and target directory.".into(),
                "Execute a short 30-second test recording combining audio and video.".into(),
                "Inspect the generated media file with a media player or analysis tool.".into(),
            ],
            expected_result: "A playable media container is produced with synchronized audio/video and no lost frames.".into(),
        },
        "toolchain" => ValidationProcedure {
            requirement_key: req_key.into(),
            steps: vec![
                "Check installed compiler version against project required version.".into(),
                "Compile a minimal hello-world or test program for the target platform.".into(),
                "Verify standard library linking and cross-compilation target presence.".into(),
            ],
            expected_result: "Compilation completes with exit code 0 and outputs an executable targeting the designated architecture.".into(),
        },
        _ => ValidationProcedure {
            requirement_key: req_key.into(),
            steps: vec![
                "Inspect physical markings, model numbers, or software version strings.".into(),
                "Confirm connection, power supply, and compatibility with host system.".into(),
                "Verify functionality with a practical smoke test before project use.".into(),
            ],
            expected_result: "Component or software operates reliably within project specifications.".into(),
        },
    }
}

/// Generates a deterministic action item for an evaluated requirement.
pub fn generate_action_item(
    req_key: &str,
    req_name: &str,
    essential: bool,
    result: &Result,
    inventory_available: bool,
    inventory_verified: bool,
    builder_task_key: Option<&str>,
) -> ActionItem {
    let proc = get_validation_procedure(req_key);
    let (priority, category, title, explanation) = match result.assessment {
        Assessment::SupportedByEvidence => {
            (
                ActionPriority::Low,
                ActionCategory::ReadyToContinue,
                format!("Proceed with {}", req_name),
                format!("Evidence indicates {} is present and satisfies requirements. Verify specific settings before full-scale use.", req_name),
            )
        }
        Assessment::PossiblySupported => {
            (
                if essential { ActionPriority::High } else { ActionPriority::Medium },
                ActionCategory::Verify,
                format!("Verify capability for {}", req_name),
                format!("System evidence hints that {} may be supported, but definitive verification is still pending.", req_name),
            )
        }
        Assessment::NeedsValidation => {
            if inventory_available && !inventory_verified {
                (
                    if essential { ActionPriority::High } else { ActionPriority::Medium },
                    ActionCategory::Verify,
                    format!("Validate inventory item for {}", req_name),
                    format!("An item matching {} exists in your inventory but is marked unverified. Verify and test it physically.", req_name),
                )
            } else {
                (
                    if essential { ActionPriority::High } else { ActionPriority::Medium },
                    ActionCategory::Test,
                    format!("Perform validation test for {}", req_name),
                    format!("Observations for {} require confirmation through functional testing.", req_name),
                )
            }
        }
        Assessment::Unknown => {
            if inventory_available && !inventory_verified {
                (
                    if essential { ActionPriority::High } else { ActionPriority::Medium },
                    ActionCategory::Identify,
                    format!("Identify equipment for {}", req_name),
                    format!("An inventory item matching {} was found but lacks complete identification or verification. Inspect labels, connectors, and specifications.", req_name),
                )
            } else {
                (
                    if essential { ActionPriority::High } else { ActionPriority::Medium },
                    ActionCategory::Verify,
                    format!("Confirm equipment presence for {}", req_name),
                    format!("No automatic evidence is available for {}. Check physical components or register verified items in inventory.", req_name),
                )
            }
        }
        Assessment::Missing => {
            (
                if essential { ActionPriority::Critical } else { ActionPriority::Medium },
                ActionCategory::Acquire,
                format!("Acquire or install {}", req_name),
                format!("{} was not detected in PATH, system hardware, or verified inventory. Obtain the component or software to proceed.", req_name),
            )
        }
        Assessment::Incompatible => {
            (
                ActionPriority::Critical,
                ActionCategory::Blocked,
                format!("Resolve incompatibility for {}", req_name),
                format!("Detected configuration for {} is incompatible with project requirements. Upgrades or alternative parts are required.", req_name),
            )
        }
    };

    let missing = match result.assessment {
        Assessment::SupportedByEvidence => vec![],
        Assessment::PossiblySupported => vec!["Direct functional confirmation".into()],
        Assessment::NeedsValidation => vec!["Physical test or driver validation".into()],
        Assessment::Unknown => vec!["Hardware or software observation".into()],
        Assessment::Missing => vec![format!("{} not found", req_name)],
        Assessment::Incompatible => vec!["Compatible component replacement".into()],
    };

    ActionItem {
        id: format!("action-{}", req_key),
        requirement_id: req_key.into(),
        title,
        explanation,
        priority,
        category,
        prerequisites: vec![],
        evidence_available: result.sources.clone(),
        missing_evidence: missing,
        validation_procedure: proc.steps,
        expected_result: proc.expected_result,
        builder_task_key: builder_task_key.map(|s| s.into()),
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum EvidenceState {
    Detected,
    NotDetected,
    Incompatible,
}

/// One observation about a capability, with its provenance.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Evidence {
    pub capability: String,
    pub state: EvidenceState,
    pub value: Option<u64>,
    pub version: Option<String>,
    pub source: String,
}

/// One acceptable way to satisfy a rule.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Alternative {
    pub capability: String,
    pub min_value: Option<u64>,
    pub min_version: Option<String>,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Rule {
    pub id: String,
    pub essential: bool,
    pub alternatives: Vec<Alternative>,
    /// Capabilities that hint at support but cannot prove it (e.g. an NVIDIA GPU for CUDA).
    pub related: Vec<String>,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Result {
    pub rule: String,
    pub essential: bool,
    pub assessment: Assessment,
    pub reasons: Vec<String>,
    pub sources: Vec<String>,
}

fn parse_version(v: &str) -> Option<Vec<u64>> {
    let digits: String = v.trim().trim_start_matches('v').chars().take_while(|c| c.is_ascii_digit() || *c == '.').collect();
    let parts: Option<Vec<u64>> = digits.split('.').filter(|p| !p.is_empty()).map(|p| p.parse().ok()).collect();
    parts.filter(|p| !p.is_empty())
}

fn evaluate_alternative(alt: &Alternative, evidence: &[&Evidence], reasons: &mut Vec<String>, sources: &mut Vec<String>) -> Assessment {
    let found: Vec<&&Evidence> = evidence.iter().filter(|e| e.capability == alt.capability).collect();
    if found.is_empty() {
        reasons.push(format!("No evidence about {} was collected.", alt.capability));
        return Assessment::Unknown;
    }
    sources.extend(found.iter().map(|e| e.source.clone()));
    let states: Vec<EvidenceState> = found.iter().map(|e| e.state).collect();
    if states.iter().any(|s| *s != states[0]) {
        reasons.push(format!("Evidence about {} conflicts; verify manually.", alt.capability));
        return Assessment::NeedsValidation;
    }
    match states[0] {
        EvidenceState::Incompatible => {
            reasons.push(format!("{} is reported as incompatible.", alt.capability));
            Assessment::Incompatible
        }
        EvidenceState::NotDetected => {
            reasons.push(format!("{} was not detected. Absence from the checked locations does not prove it is not installed.", alt.capability));
            Assessment::Missing
        }
        EvidenceState::Detected => {
            let e = found[0];
            if let Some(min) = alt.min_value {
                match e.value {
                    None => {
                        reasons.push(format!("{} was detected but its amount is unknown.", alt.capability));
                        return Assessment::NeedsValidation;
                    }
                    Some(v) if v < min => {
                        reasons.push(format!("{} is {v}, below the required {min}.", alt.capability));
                        return Assessment::Missing;
                    }
                    Some(_) => {}
                }
            }
            if let Some(min) = &alt.min_version {
                let have = e.version.as_deref().and_then(parse_version);
                let need = parse_version(min);
                match (have, need) {
                    (Some(h), Some(n)) => {
                        if h < n {
                            reasons.push(format!("{} version is older than {min}.", alt.capability));
                            return Assessment::Missing;
                        }
                    }
                    _ => {
                        reasons.push(format!("{} version could not be compared with {min}.", alt.capability));
                        return Assessment::NeedsValidation;
                    }
                }
            }
            reasons.push(format!("{} was detected.", alt.capability));
            Assessment::SupportedByEvidence
        }
    }
}

/// Assess one rule. The best alternative wins; related hints only ever yield "possibly".
pub fn assess(rule: &Rule, evidence: &[Evidence]) -> Result {
    let refs: Vec<&Evidence> = evidence.iter().collect();
    let mut reasons = Vec::new();
    let mut sources = Vec::new();
    let mut best = rule
        .alternatives
        .iter()
        .map(|a| evaluate_alternative(a, &refs, &mut reasons, &mut sources))
        .min()
        .unwrap_or(Assessment::Unknown);
    if matches!(best, Assessment::Unknown | Assessment::Missing) {
        let hint = rule.related.iter().find(|r| evidence.iter().any(|e| &e.capability == *r && e.state == EvidenceState::Detected));
        if let Some(h) = hint {
            reasons.push(format!("{h} was detected, which suggests but does not prove support. Verify it."));
            best = Assessment::PossiblySupported;
        }
    }
    sources.sort();
    sources.dedup();
    Result { rule: rule.id.clone(), essential: rule.essential, assessment: best, reasons, sources }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Summary {
    pub counts: BTreeMap<&'static str, usize>,
    /// "ALL_ESSENTIALS_SUPPORTED_BY_EVIDENCE", "GAPS_FOUND" or "NOT_VERIFIED". Never a certification.
    pub verdict: &'static str,
}

pub fn summarize(results: &[Result]) -> Summary {
    let mut counts = BTreeMap::new();
    for r in results {
        *counts.entry(r.assessment.as_str()).or_insert(0) += 1;
    }
    let essentials: Vec<&Result> = results.iter().filter(|r| r.essential).collect();
    let verdict = if essentials.iter().any(|r| matches!(r.assessment, Assessment::Missing | Assessment::Incompatible)) {
        "GAPS_FOUND"
    } else if !essentials.is_empty() && essentials.iter().all(|r| r.assessment == Assessment::SupportedByEvidence) {
        "ALL_ESSENTIALS_SUPPORTED_BY_EVIDENCE"
    } else {
        "NOT_VERIFIED"
    };
    Summary { counts, verdict }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn ev(cap: &str, state: EvidenceState, value: Option<u64>, version: Option<&str>) -> Evidence {
        Evidence { capability: cap.into(), state, value, version: version.map(Into::into), source: "fixture".into() }
    }
    fn alt(cap: &str, min_value: Option<u64>, min_version: Option<&str>) -> Alternative {
        Alternative { capability: cap.into(), min_value, min_version: min_version.map(Into::into) }
    }
    fn rule(id: &str, essential: bool, alts: Vec<Alternative>, related: &[&str]) -> Rule {
        Rule { id: id.into(), essential, alternatives: alts, related: related.iter().map(|s| s.to_string()).collect() }
    }

    #[test]
    fn detected_tool_is_supported_by_evidence() {
        let r = assess(&rule("git", true, vec![alt("tool:git", None, None)], &[]), &[ev("tool:git", EvidenceState::Detected, None, Some("2.43.0"))]);
        assert_eq!(r.assessment, Assessment::SupportedByEvidence);
        assert_eq!(r.sources, vec!["fixture"]);
    }
    #[test]
    fn no_evidence_is_unknown_and_not_detected_is_missing() {
        let rl = rule("x", true, vec![alt("tool:x", None, None)], &[]);
        assert_eq!(assess(&rl, &[]).assessment, Assessment::Unknown);
        let r = assess(&rl, &[ev("tool:x", EvidenceState::NotDetected, None, None)]);
        assert_eq!(r.assessment, Assessment::Missing);
        assert!(r.reasons[0].contains("does not prove"));
    }
    #[test]
    fn memory_and_storage_minimums() {
        let rl = rule("ram", true, vec![alt("memory-gib", Some(16), None)], &[]);
        assert_eq!(assess(&rl, &[ev("memory-gib", EvidenceState::Detected, Some(32), None)]).assessment, Assessment::SupportedByEvidence);
        assert_eq!(assess(&rl, &[ev("memory-gib", EvidenceState::Detected, Some(8), None)]).assessment, Assessment::Missing);
        assert_eq!(assess(&rl, &[ev("memory-gib", EvidenceState::Detected, None, None)]).assessment, Assessment::NeedsValidation);
    }
    #[test]
    fn version_minimums() {
        let rl = rule("py", true, vec![alt("tool:python", None, Some("3.10"))], &[]);
        assert_eq!(assess(&rl, &[ev("tool:python", EvidenceState::Detected, None, Some("Python 3.12.3"))]).assessment, Assessment::NeedsValidation);
        assert_eq!(assess(&rl, &[ev("tool:python", EvidenceState::Detected, None, Some("3.12.3"))]).assessment, Assessment::SupportedByEvidence);
        assert_eq!(assess(&rl, &[ev("tool:python", EvidenceState::Detected, None, Some("3.8.1"))]).assessment, Assessment::Missing);
        assert_eq!(assess(&rl, &[ev("tool:python", EvidenceState::Detected, None, None)]).assessment, Assessment::NeedsValidation);
    }
    #[test]
    fn alternatives_take_the_best_result() {
        let rl = rule("rec", true, vec![alt("tool:obs", None, None), alt("tool:ffmpeg", None, None)], &[]);
        let r = assess(&rl, &[ev("tool:obs", EvidenceState::NotDetected, None, None), ev("tool:ffmpeg", EvidenceState::Detected, None, None)]);
        assert_eq!(r.assessment, Assessment::SupportedByEvidence);
    }
    #[test]
    fn related_hint_is_only_possible() {
        let rl = rule("cuda", false, vec![alt("cuda", None, None)], &["gpu-nvidia"]);
        let r = assess(&rl, &[ev("gpu-nvidia", EvidenceState::Detected, None, None)]);
        assert_eq!(r.assessment, Assessment::PossiblySupported);
    }
    #[test]
    fn conflicting_evidence_needs_validation() {
        let rl = rule("x", true, vec![alt("tool:x", None, None)], &[]);
        let r = assess(&rl, &[ev("tool:x", EvidenceState::Detected, None, None), ev("tool:x", EvidenceState::NotDetected, None, None)]);
        assert_eq!(r.assessment, Assessment::NeedsValidation);
    }
    #[test]
    fn incompatible_is_reported() {
        let rl = rule("x", true, vec![alt("os-linux", None, None)], &[]);
        assert_eq!(assess(&rl, &[ev("os-linux", EvidenceState::Incompatible, None, None)]).assessment, Assessment::Incompatible);
    }
    #[test]
    fn partial_discovery_never_claims_ready() {
        let rules = [
            rule("git", true, vec![alt("tool:git", None, None)], &[]),
            rule("cam", true, vec![alt("camera", None, None)], &[]),
        ];
        let evidence = [ev("tool:git", EvidenceState::Detected, None, None)];
        let results: Vec<_> = rules.iter().map(|r| assess(r, &evidence)).collect();
        let s = summarize(&results);
        assert_eq!(s.verdict, "NOT_VERIFIED");
        assert_eq!(s.counts["UNKNOWN"], 1);
        assert_eq!(summarize(&results[..1]).verdict, "ALL_ESSENTIALS_SUPPORTED_BY_EVIDENCE");
        assert_eq!(summarize(&[]).verdict, "NOT_VERIFIED");
    }
    #[test]
    fn missing_essential_means_gaps_and_results_are_stable() {
        let rl = rule("x", true, vec![alt("tool:x", None, None)], &[]);
        let evidence = [ev("tool:x", EvidenceState::NotDetected, None, None)];
        let a = assess(&rl, &evidence);
        assert_eq!(a, assess(&rl, &evidence));
        assert_eq!(summarize(&[a]).verdict, "GAPS_FOUND");
    }

    #[test]
    fn inventory_evidence_and_quantity_rules() {
        // Test verified vs unverified items, identified vs unidentified, retired items, and quantity thresholds
        let rule_need_2 = rule("usb-cables", true, vec![Alternative { capability: "item:usb-cable".into(), min_value: Some(2), min_version: None }], &[]);

        // 1. Unverified or retired items should not provide detected evidence
        let retired_evidence = vec![
            ev("item:usb-cable", EvidenceState::NotDetected, Some(3), None),
        ];
        let r1 = assess(&rule_need_2, &retired_evidence);
        assert_eq!(r1.assessment, Assessment::Missing);

        // 2. Verified item but quantity below minimum (1 < 2) -> Missing
        let qty_1_evidence = vec![
            ev("item:usb-cable", EvidenceState::Detected, Some(1), None),
        ];
        let r2 = assess(&rule_need_2, &qty_1_evidence);
        assert_eq!(r2.assessment, Assessment::Missing);

        // 3. Verified item with sufficient quantity (2 >= 2) -> SupportedByEvidence
        let qty_2_evidence = vec![
            ev("item:usb-cable", EvidenceState::Detected, Some(2), None),
        ];
        let r3 = assess(&rule_need_2, &qty_2_evidence);
        assert_eq!(r3.assessment, Assessment::SupportedByEvidence);
    }

    #[test]
    fn test_action_item_generation_deterministic() {
        let rl = rule("mic", true, vec![alt("item:microphone", None, None)], &[]);
        let result_missing = assess(&rl, &[]);
        let action_acquire = generate_action_item(
            "microphone",
            "Microphone",
            true,
            &result_missing,
            false,
            false,
            Some("list-audio"),
        );
        assert_eq!(action_acquire.category, ActionCategory::Verify);
        assert_eq!(action_acquire.priority, ActionPriority::High);
        assert_eq!(action_acquire.builder_task_key, Some("list-audio".into()));
        assert!(!action_acquire.validation_procedure.is_empty());

        let result_supported = assess(&rl, &[ev("item:microphone", EvidenceState::Detected, Some(1), None)]);
        let action_ready = generate_action_item(
            "microphone",
            "Microphone",
            true,
            &result_supported,
            true,
            true,
            Some("list-audio"),
        );
        assert_eq!(action_ready.category, ActionCategory::ReadyToContinue);
        assert_eq!(action_ready.priority, ActionPriority::Low);

        // Missing essential requirement generates Critical Acquire action
        let r_not_found = assess(&rl, &[ev("item:microphone", EvidenceState::NotDetected, None, None)]);
        let action_missing = generate_action_item(
            "microphone",
            "Microphone",
            true,
            &r_not_found,
            false,
            false,
            Some("list-audio"),
        );
        assert_eq!(action_missing.category, ActionCategory::Acquire);
        assert_eq!(action_missing.priority, ActionPriority::Critical);

        // Incompatible requirement generates Blocked action
        let r_incomp = assess(&rl, &[ev("item:microphone", EvidenceState::Incompatible, None, None)]);
        let action_blocked = generate_action_item(
            "microphone",
            "Microphone",
            true,
            &r_incomp,
            false,
            false,
            Some("list-audio"),
        );
        assert_eq!(action_blocked.category, ActionCategory::Blocked);
        assert_eq!(action_blocked.priority, ActionPriority::Critical);
    }

    #[test]
    fn test_validation_procedures_for_standard_requirements() {
        let p_mic = get_validation_procedure("microphone");
        assert_eq!(p_mic.requirement_key, "microphone");
        assert!(p_mic.steps.len() >= 3);
        assert!(p_mic.expected_result.contains("speech"));

        let p_cam = get_validation_procedure("camera");
        assert!(p_cam.steps.iter().any(|s| s.contains("video")));

        let p_gpu = get_validation_procedure("gpu");
        assert!(p_gpu.steps.iter().any(|s| s.contains("driver")));

        let p_adb = get_validation_procedure("platform-tools");
        assert!(p_adb.steps.iter().any(|s| s.contains("adb")));
    }
}
