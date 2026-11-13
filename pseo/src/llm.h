// LLM providers (Anthropic Claude, OpenAI and Google AI Studio) over the curl binary (openspec: add-pseo-wasm-platform, 2.3).
// Claude goes through the Messages API over raw HTTP because there is no official C++ SDK.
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

// Messages API response. Content is a list of blocks: with adaptive thinking (the default on current models) a `thinking`
// block (empty text unless display is requested) can come before the `text` block, so take the text blocks only.
inline LlmResult parse_anthropic_response(int http, const std::string& body) {
    LlmResult r;
    nlohmann::json j = nlohmann::json::parse(body, nullptr, false);
    if (http != 200) {
        r.retryable = retryable_status(http);  // 429 rate limit, 5xx including 529 overloaded
        r.error = "anthropic http " + std::to_string(http);
        if (!j.is_discarded() && j.contains("error") && j["error"].is_object() && j["error"].contains("message") && j["error"]["message"].is_string())
            r.error += ": " + j["error"]["message"].get<std::string>();
        return r;
    }
    if (j.is_discarded() || !j.contains("content") || !j["content"].is_array()) { r.error = "anthropic: unexpected response shape"; r.retryable = true; return r; }
    if (j.contains("usage") && j["usage"].is_object()) {  // cache tokens are billed too; count them as input
        auto& u = j["usage"];
        r.in_tokens = u.value("input_tokens", 0) + u.value("cache_creation_input_tokens", 0) + u.value("cache_read_input_tokens", 0);
        r.out_tokens = u.value("output_tokens", 0);  // includes thinking tokens
    }
    std::string stop = j.value("stop_reason", std::string());
    if (stop == "refusal") { r.error = "anthropic: the model declined this request (stop_reason refusal)"; return r; }  // not retryable: same prompt, same answer
    if (stop == "max_tokens") { r.error = "anthropic: output was cut at max_tokens"; return r; }
    for (auto& b : j["content"])
        if (b.is_object() && b.value("type", std::string()) == "text" && b.contains("text") && b["text"].is_string()) r.text += b["text"].get<std::string>();
    if (r.text.empty()) { r.error = "anthropic: no text in response"; r.retryable = true; return r; }
    r.ok = true;
    return r;
}

// USD per million tokens (input, output) for the models this tool is configured for; unknown models are priced as the most
// expensive one so the cost cap errs on the safe side.
inline std::pair<double, double> anthropic_price(const std::string& model) {
    if (model == "claude-haiku-5-5") return {0.10, 0.50};
    if (model == "claude-sonnet-5-5" || model == "claude-sonnet-5") return {2.0, 10.0};
    if (model == "claude-opus-5-5") return {4.0, 20.0};
    return {10.0, 50.0};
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
    std::string cmd = "curl -sS --max-time 300 -X POST -H @'" + hdr + "' --data-binary @'" + bod + "' -w '\\n%{http_code}' '" + url + "' 2>&1";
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

class AnthropicProvider : public Provider {
public:
    // effort: "" (API default) or low|medium|high. Thinking is left to the model's default (adaptive).
    AnthropicProvider(std::string key, std::string model, std::string effort = "") : key_(std::move(key)), model_(std::move(model)), effort_(std::move(effort)) {}
    std::string name() const override { return "anthropic"; }
    LlmResult complete(const std::string& prompt) override {
        nlohmann::json body = {{"model", model_}, {"max_tokens", 8000}, {"messages", {{{"role", "user"}, {"content", prompt}}}}};
        if (!effort_.empty()) body["output_config"] = {{"effort", effort_}};
        int http = 0; std::string resp, err; LlmResult r;
        if (!curl_post("https://api.anthropic.com/v1/messages", "x-api-key: " + key_ + "\nanthropic-version: 2023-06-01", body.dump(), http, resp, err)) {
            r.error = err; r.retryable = true; return r;
        }
        return parse_anthropic_response(http, resp);
    }
private:
    std::string key_, model_, effort_;
};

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
