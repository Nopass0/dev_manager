//! Read a single bounded request on the board's private loopback connection.

use std::io::{self, BufRead, Read};

pub(super) const MAX_HEADERS: u64 = 8192;

/// An empty or incomplete request never reaches mutation dispatch.
pub(super) fn read(input: impl Read) -> io::Result<(String, String, Vec<u8>)> {
    let mut input = io::BufReader::new(input);
    let mut headers = input.by_ref().take(MAX_HEADERS);
    let mut line = String::new();
    let invalid = || io::Error::new(io::ErrorKind::InvalidData, "invalid board request");
    headers.read_line(&mut line)?;
    if !line.ends_with("\r\n") || line.split_whitespace().count() != 3 {
        return Err(invalid());
    }
    let (method, path) = super::parse_request_line(&line);
    let mut size = None;
    let mut json = false;
    loop {
        line.clear();
        headers.read_line(&mut line)?;
        if line == "\r\n" {
            break;
        }
        if !line.ends_with("\r\n") {
            return Err(invalid());
        }
        let (name, value) = line.split_once(':').ok_or_else(invalid)?;
        if name.eq_ignore_ascii_case("Content-Length") {
            let value = value.trim().parse::<usize>().map_err(|_| invalid())?;
            if size.replace(value).is_some() {
                return Err(invalid());
            }
        } else if name.eq_ignore_ascii_case("Transfer-Encoding") {
            return Err(invalid());
        } else if name.eq_ignore_ascii_case("Content-Type") {
            json = value.trim().eq_ignore_ascii_case("application/json");
        }
    }
    let size = size.unwrap_or(0);
    let edit = method == "POST" && path.starts_with("/api/edit/");
    if (!edit && size != 0)
        || (edit && (!json || !(1..=super::edit::MAX_EDIT_BYTES).contains(&size)))
    {
        return Err(invalid());
    }
    let mut body = vec![0; size];
    input.read_exact(&mut body)?;
    Ok((method, path, body))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn current_routes_and_complete_edit_body_are_preserved() {
        assert_eq!(
            read(
                &b"POST /api/move/t8/done HTTP/1.1\r\nHost: localhost\r\nContent-Length: 0\r\n\r\n"
                    [..]
            )
            .unwrap(),
            ("POST".into(), "/api/move/t8/done".into(), Vec::new())
        );
        let edit = b"POST /api/edit/t8 HTTP/1.1\r\nContent-Type: application/json\r\nContent-Length: 2\r\n\r\n{}";
        assert_eq!(read(&edit[..]).unwrap().2, b"{}");
    }

    #[test]
    fn incomplete_and_oversize_requests_do_not_dispatch_edits() {
        for data in [
            &b"POST /api/edit/t8 HTTP/1.1\r\nContent-Type: application/json\r\nContent-Length: 2\r\n\r\n{"[..],
            &b"POST /api/edit/t8 HTTP/1.1\r\nContent-Type: application/json\r\nContent-Length: 99999\r\n\r\n{}"[..],
            &b"POST /api/edit/t8 HTTP/1.1\r\nContent-Type: text/plain\r\nContent-Length: 2\r\n\r\n{}"[..],
        ] {
            assert!(read(data).is_err());
        }
    }
}
