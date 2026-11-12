// LLM providers (OpenAI and Google AI Studio) over the curl binary (openspec: add-pseo-wasm-platform, 2.3).
// curl is spawned instead of linking libcurl; the API key goes through a 0600 header file, never argv.
#pragma once
#include <stdlib.h>
#include <unistd.h>

#include <cstdio>
#include <filesystem>
#include <fstream>
#include <string>

#include <json.hpp>

namespace pseo {

struct LlmResult {
    bool ok = false;
    bool retryable = false;
    std::string text, error;
    int64_t in_tokens = 0, out_tokens = 0;
};

class Provider {
public:
    virtual ~Provider() = default;
    virtual std::string name() const = 0;
    virtual LlmResult complete(const std::string& prompt) = 0;  // must be thread-safe
};

inline bool retryable_status(int http) { return http == 429 || http == 408 || http >= 500; }

inline LlmResult parse_openai_response(int http, const std::string& body) {
    LlmResult r;
    nlohmann::json j = nlohmann::json::parse(body, nullptr, false);
    if (http != 200) {
        r.retryable = retryable_status(http);
        r.error = "openai http " + std::to_string(http);
        if (!j.is_discarded() && j.contains("error") && j["error"].contains("message") && j["error"]["message"].is_string())
            r.error += ": " + j["error"]["message"].get<std::string>();
        return r;
    }
    if (j.is_discarded() || !j.contains("choices") || !j["choices"].is_array() || j["choices"].empty() ||
        !j["choices"][0].contains("message") || !j["choices"][0]["message"].contains("content") ||
        !j["choices"][0]["message"]["content"].is_string()) {
        r.error = "openai: unexpected response shape"; r.retryable = true; return r;
    }
    r.ok = true; r.text = j["choices"][0]["message"]["content"].get<std::string>();
    if (j.contains("usage")) { r.in_tokens = j["usage"].value("prompt_tokens", 0); r.out_tokens = j["usage"].value("completion_tokens", 0); }
    return r;
}

inline LlmResult parse_google_response(int http, const std::string& body) {
    LlmResult r;
    nlohmann::json j = nlohmann::json::parse(body, nullptr, false);
    if (http != 200) {
        r.retryable = retryable_status(http);
        r.error = "google http " + std::to_string(http);
        if (!j.is_discarded() && j.contains("error") && j["error"].contains("message") && j["error"]["message"].is_string())
            r.error += ": " + j["error"]["message"].get<std::string>();
        return r;
    }
    if (j.is_discarded() || !j.contains("candidates") || !j["candidates"].is_array() || j["candidates"].empty() ||
        !j["candidates"][0].contains("content") || !j["candidates"][0]["content"].contains("parts") ||
        !j["candidates"][0]["content"]["parts"].is_array() || j["candidates"][0]["content"]["parts"].empty() ||
        !j["candidates"][0]["content"]["parts"][0].contains("text")) {
        r.error = "google: unexpected response shape (blocked or empty)"; r.retryable = true; return r;
    }
    r.ok = true; r.text = j["candidates"][0]["content"]["parts"][0]["text"].get<std::string>();
    if (j.contains("usageMetadata")) { r.in_tokens = j["usageMetadata"].value("promptTokenCount", 0); r.out_tokens = j["usageMetadata"].value("candidatesTokenCount", 0); }
    return r;
}

// POST json through curl. Returns false on transport failure.
inline bool curl_post(const std::string& url, const std::string& header_line, const std::string& body,
                      int& http, std::string& response, std::string& err) {
    namespace fs = std::filesystem;
    std::string tmpl = (fs::temp_directory_path() / "pseo-curl-XXXXXX").string();
    std::string dir = tmpl;
    if (!mkdtemp(dir.data())) { err = "cannot create temp dir"; return false; }  // mode 0700
    std::string hdr = dir + "/h", bod = dir + "/b";
    { std::ofstream(hdr) << header_line << "\nContent-Type: application/json\n"; std::ofstream(bod) << body; }
    std::string cmd = "curl -sS --max-time 120 -X POST -H @'" + hdr + "' --data-binary @'" + bod + "' -w '\\n%{http_code}' '" + url + "' 2>&1";
    FILE* p = popen(cmd.c_str(), "r");
    std::string out;
    if (p) { char buf[4096]; size_t n; while ((n = fread(buf, 1, sizeof buf, p)) > 0) out.append(buf, n); pclose(p); }
    fs::remove_all(dir);
    size_t nl = out.rfind('\n');
    if (!p || nl == std::string::npos) { err = "curl failed: " + out; return false; }
    try { http = std::stoi(out.substr(nl + 1)); } catch (...) { err = "curl failed: " + out; return false; }
    response = out.substr(0, nl);
    if (http == 0) { err = "transport error: " + response; return false; }
    return true;
}

class OpenAiProvider : public Provider {
public:
    OpenAiProvider(std::string key, std::string model) : key_(std::move(key)), model_(std::move(model)) {}
    std::string name() const override { return "openai"; }
    LlmResult complete(const std::string& prompt) override {
        nlohmann::json body = {{"model", model_}, {"messages", {{{"role", "user"}, {"content", prompt}}}},
                               {"response_format", {{"type", "json_object"}}}};
        int http = 0; std::string resp, err; LlmResult r;
        if (!curl_post("https://api.openai.com/v1/chat/completions", "Authorization: Bearer " + key_, body.dump(), http, resp, err)) {
            r.error = err; r.retryable = true; return r;
        }
        return parse_openai_response(http, resp);
    }
private:
    std::string key_, model_;
};

class GoogleProvider : public Provider {
public:
    GoogleProvider(std::string key, std::string model) : key_(std::move(key)), model_(std::move(model)) {}
    std::string name() const override { return "google"; }
    LlmResult complete(const std::string& prompt) override {
        nlohmann::json body = {{"contents", {{{"parts", {{{"text", prompt}}}}}}},
                               {"generationConfig", {{"responseMimeType", "application/json"}}}};
        int http = 0; std::string resp, err; LlmResult r;
        std::string url = "https://generativelanguage.googleapis.com/v1beta/models/" + model_ + ":generateContent";
        if (!curl_post(url, "x-goog-api-key: " + key_, body.dump(), http, resp, err)) { r.error = err; r.retryable = true; return r; }
        return parse_google_response(http, resp);
    }
private:
    std::string key_, model_;
};

}  // namespace pseo
