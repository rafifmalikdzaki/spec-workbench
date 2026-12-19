use url::Url;

#[derive(Debug, PartialEq, Eq)]
pub enum Destination {
    Allow,
    OpenExternal,
    Block,
}

pub fn classify(active_origin: Option<&str>, target: &Url) -> Destination {
    let Some(origin) = active_origin else {
        return Destination::Block;
    };
    let Ok(current) = Url::parse(origin) else {
        return Destination::Block;
    };
    if target.origin() == current.origin() {
        return Destination::Allow;
    }
    match target.scheme() {
        "http" | "https" => Destination::OpenExternal,
        _ => Destination::Block,
    }
}

#[cfg(test)]
mod tests {
    use super::{classify, Destination};
    use url::Url;

    const ORIGIN: &str = "http://127.0.0.1:8790";

    #[test]
    fn same_origin_is_allowed() {
        let target = Url::parse("http://127.0.0.1:8790/?view=design").unwrap();
        assert_eq!(classify(Some(ORIGIN), &target), Destination::Allow);
    }

    #[test]
    fn http_links_leave_the_workbench() {
        for target in ["https://example.com/docs", "http://example.com"] {
            assert_eq!(
                classify(Some(ORIGIN), &Url::parse(target).unwrap()),
                Destination::OpenExternal
            );
        }
    }

    #[test]
    fn non_http_schemes_and_other_origins_are_blocked_or_external() {
        for target in ["javascript:alert(1)", "file:///etc/passwd", "data:text/html,hi"] {
            assert_eq!(
                classify(Some(ORIGIN), &Url::parse(target).unwrap()),
                Destination::Block
            );
        }
        assert_eq!(
            classify(Some(ORIGIN), &Url::parse("http://127.0.0.1:9999/").unwrap()),
            Destination::OpenExternal
        );
        assert_eq!(
            classify(None, &Url::parse("http://127.0.0.1:8790/").unwrap()),
            Destination::Block
        );
    }
}
