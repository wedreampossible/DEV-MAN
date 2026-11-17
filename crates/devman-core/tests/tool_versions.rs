#![forbid(unsafe_code)]

use devman_core::tool_versions::{parse_rust_tool_output, RustTool, RustVersion, VersionError};

#[test]
fn rust_tool_output_ignores_build_metadata_only_for_release_comparison() {
    let target = RustVersion::parse("1.93.1").unwrap();
    for (tool, output) in [
        (
            RustTool::Rustc,
            "rustc 1.93.1+dfsg1-0ubuntu1 (01f6ddf75 2026-02-11)",
        ),
        (
            RustTool::Cargo,
            "cargo 1.93.1+dfsg1-0ubuntu1 (083ac5135 2025-12-15)",
        ),
    ] {
        let reported = parse_rust_tool_output(tool, output).unwrap();
        assert!(reported.same_release_as(&target));
        assert_ne!(reported, target);
        assert_eq!(reported.to_string(), "1.93.1+dfsg1-0ubuntu1");
    }
}

#[test]
fn current_source_tarball_output_and_newlines_are_supported() {
    for (tool, output) in [
        (
            RustTool::Rustc,
            "rustc 1.93.1 (01f6ddf75 2026-02-11) (built from a source tarball)\n",
        ),
        (
            RustTool::Cargo,
            "cargo 1.93.1 (083ac5135 2025-12-15) (built from a source tarball)\n",
        ),
        (
            RustTool::Rustc,
            "rustc 1.93.1 (01f6ddf75 2026-02-11) (Ubuntu 1.93.1+dfsg1-0ubuntu1)\n",
        ),
    ] {
        let reported = parse_rust_tool_output(tool, output).unwrap();
        assert!(reported.same_release_as(&RustVersion::parse("1.93.1").unwrap()));
        assert!(!reported.same_release_as(&RustVersion::parse("1.93.0").unwrap()));
    }
}

#[test]
fn prereleases_and_other_releases_remain_distinct() {
    let stable = RustVersion::parse("1.93.1").unwrap();
    let release_candidate = RustVersion::parse("1.93.1-rc.1+build.01").unwrap();
    assert!(!release_candidate.same_release_as(&stable));
    assert!(release_candidate.same_release_as(&RustVersion::parse("1.93.1-rc.1+other").unwrap()));
    assert!(!release_candidate.same_release_as(&RustVersion::parse("1.93.1-rc.2").unwrap()));
    assert!(!stable.same_release_as(&RustVersion::parse("1.93.1-0ubuntu1").unwrap()));
    assert!(!stable.same_release_as(&RustVersion::parse("1.94.1").unwrap()));
}

#[test]
fn invalid_or_unsupported_version_formats_are_not_guessed() {
    for version in [
        "",
        "1.93",
        "1.93.1.0",
        "01.93.1",
        "1..1",
        "1.93.1-",
        "1.93.1-rc.01",
        "1.93.1+",
        "1.93.1+dfsg..ubuntu",
        "1.93.1+dfsg~ubuntu",
        "1.93.1+one+two",
        "1:1.93.1+dfsg1-1ubuntu1",
        "18446744073709551616.0.0",
    ] {
        assert_eq!(
            RustVersion::parse(version),
            Err(VersionError::InvalidVersion),
            "{version:?}"
        );
    }
}

#[test]
fn malformed_output_and_wrong_tool_are_errors() {
    assert_eq!(
        parse_rust_tool_output(RustTool::Rustc, ""),
        Err(VersionError::UnexpectedOutput)
    );
    assert_eq!(
        parse_rust_tool_output(RustTool::Rustc, "cargo 1.93.1"),
        Err(VersionError::UnexpectedTool)
    );
    assert_eq!(
        parse_rust_tool_output(RustTool::Cargo, "cargo"),
        Err(VersionError::MissingVersion)
    );
    assert_eq!(
        parse_rust_tool_output(RustTool::Rustc, "rustc 1.93.1\nrelease: 1.93.1"),
        Err(VersionError::UnexpectedOutput)
    );
    assert_eq!(
        parse_rust_tool_output(RustTool::Rustc, "rustc unknown"),
        Err(VersionError::InvalidVersion)
    );
}

#[test]
fn oversized_input_is_rejected() {
    assert_eq!(
        RustVersion::parse(&"1".repeat(257)),
        Err(VersionError::InputTooLong)
    );
    assert_eq!(
        parse_rust_tool_output(RustTool::Rustc, &"x".repeat(4097)),
        Err(VersionError::InputTooLong)
    );
}
