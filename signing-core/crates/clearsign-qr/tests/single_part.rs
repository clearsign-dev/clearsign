//! Keep the parser and reassembler on the same message size contract.
use clearsign_qr::{Decoder, Error, bytewords, ur};

fn single(kind: &str, payload: &[u8]) -> String {
    format!("ur:{kind}/{}", bytewords::encode(payload))
}

#[test]
fn checksum_only_is_not_a_message_and_does_not_select_a_type() {
    assert!(clearsign_qr::decode_sign_request(&[]).is_err());
    let mut decoder = Decoder::new();
    let empty = single("eth-sign-request", &[]);
    assert!(matches!(decoder.receive(&empty), Err(Error::Ur(_))));
    assert!(matches!(ur::parse(&empty), Err(Error::Ur(_))));
    assert_eq!(decoder.message(), None);
    assert_eq!(decoder.progress(), (0, 0));
    let next = single("bytes", &[0x40]);
    assert_eq!(decoder.receive(&next), Ok(Some([0x40].as_slice())));
}

#[test]
fn size_limit_includes_the_payload_only() {
    let mut decoder = Decoder::new();
    let too_large = single("bytes", &vec![0; ur::MAX_MESSAGE_LEN + 1]);
    assert!(matches!(ur::parse(&too_large), Err(Error::Ur(_))));
    assert!(matches!(decoder.receive(&too_large), Err(Error::Ur(_))));
    assert_eq!(decoder.message(), None);
    let payload = vec![0; ur::MAX_MESSAGE_LEN];
    let valid = single("eth-sign-request", &payload);
    assert_eq!(decoder.receive(&valid), Ok(Some(payload.as_slice())));
}
