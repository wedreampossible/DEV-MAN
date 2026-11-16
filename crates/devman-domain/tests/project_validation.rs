#![forbid(unsafe_code)]

// C1-T05: first executable domain-validation cases. The DB/no-row
// portion of T05 will be added to the real storage harness before storage code.
use devman_domain::{CreatedUtcUs, PageLimit, ProjectId, ProjectName, ProjectStatus};

#[test]
fn c1_t05_id_exact_lower_hex_and_nonzero() {
    let text = "000102030405060708090a0b0c0d0e0f";
    let id = ProjectId::parse(text).expect("valid stable synthetic identity");
    assert_eq!(id.as_bytes(), &[0,1,2,3,4,5,6,7,8,9,10,11,12,13,14,15]);
    assert_eq!(id.to_string(), text);
    for bad in ["", "00000000000000000000000000000000",
                "000102030405060708090A0B0C0D0E0F",
                "000102030405060708090a0b0c0d0e0g",
                "000102030405060708090a0b0c0d0e0",
                "000102030405060708090a0b0c0d0e0ff",
                " 000102030405060708090a0b0c0d0e0f",
                "00010203-0405-0607-0809-0a0b0c0d0e0f"] {
        assert!(ProjectId::parse(bad).is_err(), "accepted invalid ID {bad:?}");
    }
}

#[test]
fn c1_t05_name_trim_then_validate_exact_utf8() {
    assert_eq!(ProjectName::parse("\t\u{2003}Lab α\n").unwrap().as_str(), "Lab α");
    for bad in ["", " \t\n\u{2003}", "a\0b", "a\nb", "a\tb", "a\u{007f}b", "\u{0000}Lab"] {
        assert!(ProjectName::parse(bad).is_err(), "accepted invalid name {bad:?}");
    }
    let ascii = "x".repeat(128);
    assert_eq!(ProjectName::parse(&ascii).unwrap().as_str().len(), 128);
    assert!(ProjectName::parse(&"x".repeat(129)).is_err());
    let utf8 = "é".repeat(64);
    assert_eq!(ProjectName::parse(&utf8).unwrap().as_str().len(), 128);
    assert!(ProjectName::parse(&"é".repeat(65)).is_err());
    assert_ne!(ProjectName::parse("é").unwrap().as_str(),
               ProjectName::parse("e\u{0301}").unwrap().as_str());
    assert_ne!(ProjectName::parse("Lab").unwrap().as_str(),
               ProjectName::parse("lab").unwrap().as_str());
    let sql_shaped = "x'); DROP TABLE projects; --";
    assert_eq!(ProjectName::parse(sql_shaped).unwrap().as_str(), sql_shaped);
}

#[test]
fn c1_t05_status_timestamp_and_page_bounds() {
    assert_eq!(ProjectStatus::parse("planned").unwrap(), ProjectStatus::Planned);
    assert_eq!(ProjectStatus::Planned.as_str(), "planned");
    for bad in ["", "Planned", "running", "completed", " planned "] {
        assert!(ProjectStatus::parse(bad).is_err());
    }
    assert_eq!(CreatedUtcUs::new(0).unwrap().get(), 0);
    assert_eq!(CreatedUtcUs::new(i64::MAX).unwrap().get(), i64::MAX);
    assert!(CreatedUtcUs::new(-1).is_err());
    assert!(CreatedUtcUs::new(i64::MIN).is_err());
    assert_eq!(PageLimit::new(1).unwrap().get(), 1);
    assert_eq!(PageLimit::new(100).unwrap().get(), 100);
    assert!(PageLimit::new(0).is_err());
    assert!(PageLimit::new(101).is_err());
    assert!(PageLimit::new(usize::MAX).is_err());
}
