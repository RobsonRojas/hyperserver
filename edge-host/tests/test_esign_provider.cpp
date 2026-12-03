// Unit tests for core/esign_provider.h (openspec: add-e-signature-providers, 3.1).
#include <cstdio>

#include "core/esign_provider.h"

namespace {
int failures = 0;
#define EXPECT_TRUE(cond)                                                              \
    do {                                                                               \
        if (!(cond)) {                                                                 \
            std::fprintf(stderr, "%s:%d: expected true: %s\n", __FILE__, __LINE__, #cond); \
            ++failures;                                                                \
        }                                                                              \
    } while (0)
using namespace core::esign_provider;
}  // namespace

int main() {
    EXPECT_TRUE(zapsign_state(json{{"status", "pending"}}) == "pending");
    EXPECT_TRUE(zapsign_state(json{{"status", "signed"}}) == "signed");
    EXPECT_TRUE(zapsign_state(json{{"status", "SIGNED"}}) == "signed");
    EXPECT_TRUE(zapsign_state(json{{"status", "refused"}}) == "refused");
    EXPECT_TRUE(zapsign_state(json{{"status", "canceled"}}) == "refused");
    EXPECT_TRUE(zapsign_state(json{{"status", "expired"}}) == "expired");
    // as the real sandbox answered after a refusal made through POST /refuse/ (the signer stayed "link-opened")
    EXPECT_TRUE(zapsign_state(json{{"status", "recusado"}, {"rejected_reason", "x"}, {"signers", json::array({json{{"status", "link-opened"}}})}}) == "refused");
    EXPECT_TRUE(zapsign_state(json{{"status", "Recusado"}}) == "refused" && zapsign_state(json{{"status", "cancelado"}}) == "refused");
    EXPECT_TRUE(zapsign_state(json{{"status", "assinado"}}) == "signed" && zapsign_state(json{{"status", "expirado"}}) == "expired");
    EXPECT_TRUE(zapsign_state(json{{"status", "pending"}, {"signers", json::array({json{{"status", "link-opened"}}})}}) == "pending");
    EXPECT_TRUE(zapsign_state(json{{"status", "weird"}}) == "pending");     // unknown stays pending
    EXPECT_TRUE(zapsign_state(json::object()) == "pending");
    EXPECT_TRUE(zapsign_state(json{{"status", 7}}) == "pending");           // wrong type
    EXPECT_TRUE(zapsign_state(json{{"status", "pending"}, {"signers", json::array({json{{"status", "refused"}}})}}) == "refused");
    EXPECT_TRUE(zapsign_state(json{{"status", "pending"}, {"signers", json::array({json{{"status", "new"}}, 3})}}) == "pending");
    EXPECT_TRUE(zapsign_state(json{{"status", "signed"}, {"signers", json::array({json{{"status", "refused"}}})}}) == "signed");  // final stays
    EXPECT_TRUE(zapsign_webhook_document(json("{\"event_type\":\"doc_signed\",\"token\":\"abc\"}")) == "abc");
    EXPECT_TRUE(zapsign_webhook_document(json{{"token", "abc"}}) == "abc");
    EXPECT_TRUE(zapsign_webhook_document(json("{}")).empty());
    EXPECT_TRUE(zapsign_webhook_document(json("not json")).empty());
    EXPECT_TRUE(zapsign_webhook_document(json{{"token", 5}}).empty());
    EXPECT_TRUE(zapsign_webhook_document(json{{"token", std::string(201, 'x')}}).empty());
    EXPECT_TRUE(pct_encode("a/b c?") == "a%2Fb%20c%3F");
    EXPECT_TRUE(pct_encode("AZaz09-._~") == "AZaz09-._~");
    // Clicksign
    const std::string D = "11111111-2222-3333-4444-555555555555", E = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee";
    EXPECT_TRUE(is_uuid(D) && is_uuid(E));
    EXPECT_TRUE(!is_uuid("") && !is_uuid("x") && !is_uuid(D + "0") && !is_uuid("1111111122223333444455555555555555"));
    EXPECT_TRUE(!is_uuid("1111111g-2222-3333-4444-555555555555") && !is_uuid("11111111_2222-3333-4444-555555555555"));
    EXPECT_TRUE(clicksign_pack(E, D) == D + "." + E);
    EXPECT_TRUE(clicksign_pack("bad", D).empty() && clicksign_pack(E, "bad").empty());
    std::string env, doc;
    EXPECT_TRUE(clicksign_unpack(D + "." + E, env, doc) && env == E && doc == D);
    EXPECT_TRUE(!clicksign_unpack(D + "-" + E, env, doc) && !clicksign_unpack("short", env, doc) && !clicksign_unpack(D + "." + D.substr(1) + "x", env, doc));
    EXPECT_TRUE(external_like("clicksign", D) == D + ".%");
    EXPECT_TRUE(external_like("clicksign", "50%_off").empty());   // not a uuid: exact match, never a wildcard
    EXPECT_TRUE(external_like("zapsign", D).empty());
    EXPECT_TRUE(clicksign_state(json{{"status", "running"}}, false) == "pending");
    EXPECT_TRUE(clicksign_state(json{{"status", "draft"}}, true) == "pending");
    EXPECT_TRUE(clicksign_state(json{{"status", "closed"}}, true) == "signed");
    EXPECT_TRUE(clicksign_state(json{{"status", "closed"}}, false) == "pending");  // closed at the deadline with no file
    EXPECT_TRUE(clicksign_state(json{{"status", "CLOSED"}}, true) == "signed");
    EXPECT_TRUE(clicksign_state(json{{"status", "canceled"}}, false) == "refused");
    EXPECT_TRUE(clicksign_state(json{{"status", "weird"}}, true) == "pending");
    EXPECT_TRUE(clicksign_state(json::object(), true) == "pending");
    EXPECT_TRUE(clicksign_webhook_document(json("{\"event\":{\"name\":\"document_closed\"},\"document\":{\"key\":\"" + D + "\"}}")) == D);
    EXPECT_TRUE(clicksign_webhook_document(json{{"document", json{{"key", D}}}}) == D);
    EXPECT_TRUE(clicksign_webhook_document(json{{"document", json{{"key", "not-a-uuid"}}}}).empty());
    EXPECT_TRUE(clicksign_webhook_document(json{{"document", "x"}}).empty());
    EXPECT_TRUE(clicksign_webhook_document(json("{}")).empty() && clicksign_webhook_document(json("nope")).empty());
    // D4Sign
    EXPECT_TRUE(d4sign_state(json{{"statusId", "4"}}) == "signed");
    EXPECT_TRUE(d4sign_state(json{{"statusId", 4}}) == "signed");
    EXPECT_TRUE(d4sign_state(json{{"statusId", "6"}}) == "refused");
    for (const char* pending : {"1", "2", "3", "5", "7", "0", "x", ""}) EXPECT_TRUE(d4sign_state(json{{"statusId", pending}}) == "pending");
    EXPECT_TRUE(d4sign_state(json::array({json{{"statusId", "4"}}})) == "signed");   // a list with one document
    EXPECT_TRUE(d4sign_state(json::array()) == "pending" && d4sign_state(json::object()) == "pending" && d4sign_state(json("x")) == "pending");
    EXPECT_TRUE(d4sign_state(json{{"statusId", json::array()}}) == "pending");
    EXPECT_TRUE(d4sign_webhook_document(json{{"uuid", D}, {"type_post", "1"}}) == D);
    EXPECT_TRUE(d4sign_webhook_document(json("{\"uuid\":\"" + D + "\"}")) == D);
    EXPECT_TRUE(d4sign_webhook_document(json{{"uuid", "nope"}}).empty() && d4sign_webhook_document(json{{"uuid", 7}}).empty());
    EXPECT_TRUE(d4sign_webhook_document(json::object()).empty() && d4sign_webhook_document(json("nope")).empty());
    // webhook bodies
    EXPECT_TRUE(percent_decode("a%20b+c%2F%zz%4") == "a b c/%zz%4");
    json f1 = webhook_fields("uuid=" + D + "&type_post=1&message=Finished+document", "application/x-www-form-urlencoded");
    EXPECT_TRUE(f1.is_object() && f1["uuid"] == D && f1["type_post"] == "1" && f1["message"] == "Finished document");
    json f2 = webhook_fields("--XX\r\nContent-Disposition: form-data; name=\"uuid\"\r\n\r\n" + D + "\r\n--XX\r\nContent-Disposition: form-data; name=\"type_post\"\r\n\r\n4\r\n--XX--\r\n", "multipart/form-data; boundary=XX");
    EXPECT_TRUE(f2.is_object() && f2["uuid"] == D && f2["type_post"] == "4");
    EXPECT_TRUE(webhook_fields("{\"uuid\":\"x\"}", "application/json")["uuid"] == "x");
    EXPECT_TRUE(webhook_fields("nope", "application/json").is_null() && webhook_fields("[1]", "application/json").is_null());
    EXPECT_TRUE(webhook_fields("garbage", "multipart/form-data; boundary=XX").is_null());
    EXPECT_TRUE(webhook_fields("uuid=" + D, "application/x-www-form-urlencoded").is_object());
    EXPECT_TRUE(d4sign_webhook_document(webhook_fields("uuid=" + D + "&type_post=1", "application/x-www-form-urlencoded")) == D);
    // Autentique
    EXPECT_TRUE(autentique_id("asc7d2ab-1_X") && !autentique_id("") && !autentique_id("a b") && !autentique_id("a\"b") && !autentique_id("a{b}") && !autentique_id(std::string(81, 'a')));
    auto sig = [](bool signed_, bool rejected) { json j = json::object(); j["signed"] = signed_ ? json{{"created_at", "x"}} : json(); j["rejected"] = rejected ? json{{"created_at", "x"}} : json(); return j; };
    EXPECT_TRUE(autentique_state(json{{"signatures", json::array({sig(true, false)})}}) == "signed");
    EXPECT_TRUE(autentique_state(json{{"signatures", json::array({sig(false, false)})}}) == "pending");
    EXPECT_TRUE(autentique_state(json{{"signatures", json::array({sig(false, true)})}}) == "refused");
    EXPECT_TRUE(autentique_state(json{{"signatures", json::array({sig(true, false), sig(false, false)})}}) == "pending");   // all must sign
    EXPECT_TRUE(autentique_state(json{{"signatures", json::array({sig(true, false), sig(false, true)})}}) == "refused");
    EXPECT_TRUE(autentique_state(json{{"signatures", json::array()}}) == "pending");                                     // none: never signed
    EXPECT_TRUE(autentique_state(json{{"signatures", json::array({json{{"signed_unapproved", json{{"created_at", "x"}}}}})}}) == "pending");
    EXPECT_TRUE(autentique_state(json{{"data", json{{"document", json{{"signatures", json::array({sig(true, false)})}}}}}}) == "signed");
    EXPECT_TRUE(autentique_state(json::object()) == "pending" && autentique_state(json("x")) == "pending" && autentique_state(json{{"signatures", 3}}) == "pending");
    EXPECT_TRUE(autentique_state(json{{"signatures", json::array({3})}}) == "pending");
    json whDoc = {{"event", json{{"type", "document.finished"}, {"data", json{{"object", "document"}, {"id", "abc123"}}}}}};
    json whSig = {{"event", json{{"type", "signature.accepted"}, {"data", json{{"object", "signature"}, {"public_id", "s1"}, {"document", "abc123"}}}}}};
    json whSigObj = {{"event", json{{"type", "signature.rejected"}, {"data", json{{"object", "signature"}, {"document", json{{"id", "abc123"}}}}}}}};
    EXPECT_TRUE(autentique_webhook_document(whDoc) == "abc123" && autentique_webhook_document(whSig) == "abc123" && autentique_webhook_document(whSigObj) == "abc123");
    EXPECT_TRUE(autentique_webhook_document(json(whDoc.dump())) == "abc123");
    EXPECT_TRUE(autentique_webhook_document(json{{"event", json{{"data", json{{"object", "document"}, {"id", "a\"b"}}}}}}).empty());
    EXPECT_TRUE(autentique_webhook_document(json::object()).empty() && autentique_webhook_document(json("nope")).empty() && autentique_webhook_document(json{{"event", 1}}).empty());
    EXPECT_TRUE(autentique_host("https://api.autentique.com.br/x") && autentique_host("https://files.autentique.com.br:443/x?y=1"));
    EXPECT_TRUE(!autentique_host("http://api.autentique.com.br/x") && !autentique_host("https://evilautentique.com.br/x") && !autentique_host("https://autentique.com.br.evil.com/x") && !autentique_host("https://s3.amazonaws.com/x") && !autentique_host("nope"));
    // DocuSign
    EXPECT_TRUE(base64url_from_standard("a+b/c==") == "a-b_c" && base64url_from_standard("QUJD") == "QUJD" && base64url_from_standard("") == "");
    EXPECT_TRUE(docusign_state(json{{"status", "completed"}}) == "signed" && docusign_state(json{{"status", "Completed"}}) == "signed");
    EXPECT_TRUE(docusign_state(json{{"status", "declined"}}) == "refused" && docusign_state(json{{"status", "voided"}}) == "expired");
    for (const char* pending : {"sent", "delivered", "created", "signed", "processing", "weird", ""}) EXPECT_TRUE(docusign_state(json{{"status", pending}}) == "pending");
    EXPECT_TRUE(docusign_state(json::object()) == "pending" && docusign_state(json{{"status", 5}}) == "pending");
    EXPECT_TRUE(docusign_webhook_envelope(json{{"event", "envelope-completed"}, {"data", json{{"envelopeId", D}}}}) == D);
    EXPECT_TRUE(docusign_webhook_envelope(json{{"envelopeId", D}}) == D);
    EXPECT_TRUE(docusign_webhook_envelope(json{{"uri", "/restapi/v2.1/accounts/" + E + "/envelopes/" + D}}) == D);
    EXPECT_TRUE(docusign_webhook_envelope(json(json{{"data", json{{"envelopeId", D}}}}.dump())) == D);
    EXPECT_TRUE(docusign_webhook_envelope(json{{"data", json{{"envelopeId", "x"}}}}).empty() && docusign_webhook_envelope(json::object()).empty() && docusign_webhook_envelope(json("nope")).empty());
    EXPECT_TRUE(docusign_base_ok("https://demo.docusign.net") && docusign_base_ok("https://na3.docusign.net/x") && docusign_base_ok("https://eu.docusign.net"));
    EXPECT_TRUE(!docusign_base_ok("http://demo.docusign.net") && !docusign_base_ok("https://docusign.net") && !docusign_base_ok("https://evil.com") &&
                !docusign_base_ok("https://demo.docusign.net.evil.com") && !docusign_base_ok("https://evildocusign.net") && !docusign_base_ok("https://demo.docusign.net:8443") &&
                !docusign_base_ok("https://demo.docusign.net@evil.com") && !docusign_base_ok("https://a b.docusign.net") && !docusign_base_ok(""));
    // gov.br manual: structural signature check
    auto signed_pdf = [](const std::string& contents_hex) {
        // %PDF-1.7 + body, then a signature dictionary whose /Contents gap is "<hex>"
        std::string pre = "%PDF-1.7\n1 0 obj<<>>endobj\n7 0 obj<</Type/Sig/Filter/Adobe.PPKLite/SubFilter/ETSI.CAdES.detached/ByteRange ";
        std::string gap = "<" + contents_hex + ">";
        // fixed-width numbers, so the length of the ByteRange text does not depend on them
        char range[64];
        std::snprintf(range, sizeof range, "[0 %010d %010d %010d]", 0, 0, 0);
        std::string mid = std::string(range) + "/Contents ";
        size_t a = pre.size() + mid.size();           // the gap starts here
        size_t c = a + gap.size();
        std::string tail = ">>endobj\ntrailer<<>>\n%%EOF\n";
        size_t total = c + tail.size();
        std::snprintf(range, sizeof range, "[0 %010d %010d %010d]", static_cast<int>(a), static_cast<int>(c), static_cast<int>(total - c));
        return pre + range + "/Contents " + gap + tail;
    };
    std::string good = signed_pdf("30820abc12345def");
    EXPECT_TRUE(pdf_has_digital_signature(good));
    EXPECT_TRUE(!pdf_has_digital_signature(signed_pdf("0000000000000000")));          // an empty placeholder
    EXPECT_TRUE(!pdf_has_digital_signature(signed_pdf("zz20abc12345defg")));          // not hex
    EXPECT_TRUE(!pdf_has_digital_signature("%PDF-1.4\n1 0 obj<<>>endobj\n%%EOF\n"));  // no signature at all
    EXPECT_TRUE(!pdf_has_digital_signature("MZ" + good.substr(2)));                    // not a PDF
    EXPECT_TRUE(!pdf_has_digital_signature(good.substr(0, good.size() - 30)));        // truncated: the ranges do not fit
    std::string moved = good;
    moved.replace(moved.find("/Contents <") + 10, 1, "[");                             // the gap no longer starts with '<'
    EXPECT_TRUE(!pdf_has_digital_signature(moved));
    EXPECT_TRUE(!pdf_has_digital_signature("%PDF-1.7\n/ByteRange [0 5 6 7]\n"));        // numbers out of the file
    EXPECT_TRUE(!pdf_has_digital_signature("%PDF-1.7\n/ByteRange [1 5 60 7]\n"));       // does not start at 0
    EXPECT_TRUE(!pdf_has_digital_signature("%PDF-1.7\n/ByteRange [0 5 x 7]\n/ByteRange\n/ByteRange [0"));
    EXPECT_TRUE(!pdf_has_digital_signature("") && !pdf_has_digital_signature("%PDF-"));
    std::string original = "%PDF-1.7\n1 0 obj<<>>endobj\n";
    EXPECT_TRUE(pdf_extends(original + "more", original) && !pdf_extends(original, original) && !pdf_extends("other" + original, original) && !pdf_extends("x", ""));
    EXPECT_TRUE(govbr_key_ok(std::string(64, 'a')) && govbr_key_ok(std::string(32, 'a') + std::string(32, '0')) && !govbr_key_ok(std::string(63, 'a')) && !govbr_key_ok(std::string(64, 'g')) && !govbr_key_ok(""));
    if (failures) { std::fprintf(stderr, "%d failure(s)\n", failures); return 1; }
    std::puts("ok");
    return 0;
}
