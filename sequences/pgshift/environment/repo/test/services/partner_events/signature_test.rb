require "test_helper"

class PartnerEventsSignatureTest < ActiveSupport::TestCase
  SECRET = "whsec_0123456789abcdef"

  test "a signature verifies over the exact body and time" do
    at = Time.utc(2026, 11, 30, 10)
    header = PartnerEvents::Signature.header(SECRET, '{"id":"evt_1"}', at: at)
    assert_match(/\At=\d+,v1=\h{64}\z/, header)
    assert PartnerEvents::Signature.verify!(SECRET, '{"id":"evt_1"}', header, now: at + 60)
    assert_raises(PartnerEvents::Signature::Invalid) { PartnerEvents::Signature.verify!(SECRET, '{"id":"evt_2"}', header, now: at) }
    assert_raises(PartnerEvents::Signature::Invalid) { PartnerEvents::Signature.verify!("whsec_other", '{"id":"evt_1"}', header, now: at) }
    assert_raises(PartnerEvents::Signature::Invalid) { PartnerEvents::Signature.verify!(SECRET, '{"id":"evt_1"}', header, now: at + 301) }
    assert_raises(PartnerEvents::Signature::Invalid) { PartnerEvents::Signature.verify!(SECRET, "{}", "v1=abc", now: at) }
  end
end
