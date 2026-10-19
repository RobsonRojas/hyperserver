#include <iostream>
#include <sys/socket.h>
#include <netinet/in.h>
#include <arpa/inet.h>
#include <unistd.h>
#include <sys/wait.h>
#include <signal.h>
#include <cstdlib>
#include <cctype>
#include <cstring>
#include <chrono>

#include <sys/sendfile.h>
#include <sys/stat.h>
#include <fcntl.h>
#include <string>

#include "migrations.h"
#include "dotenv.h"
#include "models.h"
#include "api.h"
#include "routes.h"
#include "auth.h"
#include "deploy.h"
#include "../vendor/nlohmann/json.hpp"
#include <sqlite_orm/sqlite_orm.h>

#define PORT 8080
#define NUM_WORKERS 4

// Task 2.4: Zero-copy static asset delivery
std::string content_type_for(const std::string& filepath) {
    auto ends_with = [&](const char* suffix) {
        size_t n = strlen(suffix);
        return filepath.size() >= n && filepath.compare(filepath.size() - n, n, suffix) == 0;
    };
    if (ends_with(".html") || ends_with(".htm")) return "text/html; charset=utf-8";
    if (ends_with(".css")) return "text/css; charset=utf-8";
    if (ends_with(".js")) return "application/javascript; charset=utf-8";
    if (ends_with(".json")) return "application/json";
    if (ends_with(".svg")) return "image/svg+xml";
    if (ends_with(".png")) return "image/png";
    if (ends_with(".jpg") || ends_with(".jpeg")) return "image/jpeg";
    if (ends_with(".gif")) return "image/gif";
    if (ends_with(".webp")) return "image/webp";
    if (ends_with(".ico")) return "image/x-icon";
    if (ends_with(".woff2")) return "font/woff2";
    return "application/octet-stream";
}

void serve_static_file(int client_fd, const std::string& filepath) {
    // An empty path means the request was rejected by path confinement; return
    // 404 with no body so we never disclose whether the target file exists.
    int file_fd = filepath.empty() ? -1 : open(filepath.c_str(), O_RDONLY);
    if (file_fd < 0) {
        const char *not_found = "HTTP/1.1 404 Not Found\nContent-Length: 0\n\n";
        api::record_raw_response(404, 0);
        send(client_fd, not_found, strlen(not_found), 0);
        return;
    }

    struct stat stat_buf;
    fstat(file_fd, &stat_buf);

    std::string header = "HTTP/1.1 200 OK\nContent-Type: " + content_type_for(filepath) +
                         "\nContent-Length: " + std::to_string(stat_buf.st_size) + "\n\n";
    api::record_raw_response(200, static_cast<size_t>(stat_buf.st_size));
    send(client_fd, header.c_str(), header.length(), 0);

    off_t offset = 0;
    sendfile(client_fd, file_fd, &offset, stat_buf.st_size);
    close(file_fd);
}

using json = nlohmann::json;

inline auto init_db() {
    using namespace sqlite_orm;
    return make_storage("hosting_admin.sqlite",
                        make_table("schema_migrations",
                                   make_column("version", &SchemaMigration::version, primary_key())),
                        make_table("schema_seeds",
                                   make_column("version", &SchemaSeed::version, primary_key())),
                        make_table("roles",
                                   make_column("id", &Role::id, primary_key().autoincrement()),
                                   make_column("name", &Role::name)),
                        make_table("users",
                                   make_column("id", &User::id, primary_key().autoincrement()),
                                   make_column("username", &User::username),
                                   make_column("password_hash", &User::password_hash),
                                   make_column("password_salt", &User::password_salt),
                                   make_column("role_id", &User::role_id),
                                   make_column("email", &User::email),
                                   make_column("created_at", &User::created_at)),
                        make_table("applications",
                                   make_column("id", &Application::id, primary_key().autoincrement()),
                                   make_column("name", &Application::name),
                                   make_column("domain", &Application::domain),
                                   make_column("user_id", &Application::user_id),
                                   make_column("created_at", &Application::created_at)),
                        make_table("sessions",
                                   // The physical column keeps its original name
                                   // ("token") but now stores a hash of the token.
                                   make_column("token", &Session::token_hash, primary_key()),
                                   make_column("user_id", &Session::user_id),
                                   make_column("expires_at", &Session::expires_at)),
                        make_table("password_resets",
                                   make_column("id", &PasswordReset::id, primary_key().autoincrement()),
                                   make_column("user_id", &PasswordReset::user_id),
                                   make_column("token", &PasswordReset::token),
                                   make_column("expires_at", &PasswordReset::expires_at),
                                   make_column("used", &PasswordReset::used),
                                   make_column("created_at", &PasswordReset::created_at)),
                        make_table("user_sites",
                                   make_column("id", &UserSite::id, primary_key().autoincrement()),
                                   make_column("user_id", &UserSite::user_id),
                                   make_column("name", &UserSite::name),
                                   make_column("domain", &UserSite::domain),
                                   make_column("template", &UserSite::template_name),
                                   make_column("created_at", &UserSite::created_at)),
                        make_table("consents",
                                   make_column("id", &Consent::id, primary_key().autoincrement()),
                                   make_column("user_id", &Consent::user_id),
                                   make_column("consent_type", &Consent::consent_type),
                                   make_column("granted_at", &Consent::granted_at),
                                   make_column("ip", &Consent::ip),
                                   make_column("user_agent", &Consent::user_agent)),
                        make_table("custom_domains",
                                   make_column("id", &CustomDomain::id, primary_key().autoincrement()),
                                   make_column("user_id", &CustomDomain::user_id),
                                   make_column("site_id", &CustomDomain::site_id),
                                   make_column("domain", &CustomDomain::domain, unique()),
                                   make_column("created_at", &CustomDomain::created_at)));
}

using json = nlohmann::json;

// Best-effort extraction of method and path from a full or partial request
// line, used for access logging even when the request was rejected before
// parsing (413/408). The query string is dropped so query tokens never reach
// the log.
inline void best_effort_request_line(const std::string& request,
                                     std::string& method, std::string& path) {
    size_t sp = request.find(' ');
    if (sp == std::string::npos || sp == 0 || sp > 16) return;
    std::string m = request.substr(0, sp);
    if (m.find_first_of("\r\n") != std::string::npos) return;
    method = m;
    size_t sp2 = request.find(' ', sp + 1);
    if (sp2 == std::string::npos) return;
    std::string p = request.substr(sp + 1, sp2 - (sp + 1));
    size_t q = p.find('?');
    if (q != std::string::npos) p = p.substr(0, q);
    path = p;
}

void worker_process(int server_fd, int worker_slot) {

    api::metrics_set_worker(worker_slot, getpid());

    // Basic sigaltstack setup for crash handling (Task 2.1 prep)
    stack_t ss;
    ss.ss_sp = malloc(SIGSTKSZ);
    if (ss.ss_sp == NULL) {
        perror("malloc");
        exit(EXIT_FAILURE);
    }
    ss.ss_size = SIGSTKSZ;
    ss.ss_flags = 0;
    if (sigaltstack(&ss, NULL) == -1) {
        perror("sigaltstack");
        exit(EXIT_FAILURE);
    }

    struct sigaction sa;
    sa.sa_flags = SA_ONSTACK;
    sa.sa_sigaction = [](int sig, siginfo_t *si, void *unused) {
        _exit(139); // Exit cleanly on segfault
    };
    sigemptyset(&sa.sa_mask);
    sigaction(SIGSEGV, &sa, NULL);

    while (true) {
        struct sockaddr_in address;
        int addrlen = sizeof(address);
        int new_socket = accept(server_fd, (struct sockaddr *)&address, (socklen_t*)&addrlen);
        if (new_socket < 0) {
            continue;
        }
        api::reset_response();
        // Latency is measured from the moment the connection is accepted to the
        // moment the response has been sent — not from the previous loop turn,
        // so idle wait in accept() is not counted.
        auto req_start = std::chrono::steady_clock::now();
        
        // Bound how long a client may take to send a request (Task 7.2): a
        // stalled peer makes read() return EAGAIN/EWOULDBLOCK instead of
        // blocking a worker forever.
        struct timeval recv_timeout;
        recv_timeout.tv_sec = api::read_timeout_seconds();
        recv_timeout.tv_usec = 0;
        setsockopt(new_socket, SOL_SOCKET, SO_RCVTIMEO, &recv_timeout, sizeof(recv_timeout));

        // Read the complete HTTP request. A single read() is not enough: the
        // client (and the network) may deliver the headers and the body in
        // separate segments, which used to leave the body empty for POSTs.
        // Both the header block and the body are size-bounded (Task 7.1).
        char buffer[4096];
        std::string request;
        bool headers_complete = false;
        bool have_content_length = false;
        bool too_large = false;
        size_t header_end = std::string::npos;
        size_t header_delim = 4; // "\r\n\r\n"
        size_t content_length = 0;
        const size_t max_header = api::max_header_bytes();
        const size_t max_body = api::max_body_bytes();

        while (true) {
            ssize_t n = read(new_socket, buffer, sizeof(buffer));
            if (n < 0) {
                if (errno == EINTR) continue;
                break; // timeout (EAGAIN/EWOULDBLOCK) or error: handled below
            }
            if (n == 0) break; // peer closed before the request was complete
            request.append(buffer, static_cast<size_t>(n));

            if (!headers_complete) {
                header_end = request.find("\r\n\r\n");
                header_delim = 4;
                if (header_end == std::string::npos) {
                    header_end = request.find("\n\n");
                    header_delim = 2;
                }
                if (header_end != std::string::npos) {
                    headers_complete = true;
                    std::string head = request.substr(0, header_end);
                    for (char& c : head) c = static_cast<char>(tolower(static_cast<unsigned char>(c)));
                    size_t cl = head.find("content-length:");
                    if (cl != std::string::npos) {
                        size_t line_end = head.find('\n', cl);
                        std::string val = head.substr(
                            cl + 15, line_end == std::string::npos ? std::string::npos : line_end - (cl + 15));
                        content_length = static_cast<size_t>(strtoul(val.c_str(), nullptr, 10));
                        have_content_length = true;
                    }
                } else if (request.size() > max_header) {
                    too_large = true;
                    break;
                }
            }

            if (headers_complete) {
                if (have_content_length && content_length > max_body) {
                    too_large = true;
                    break;
                }
                size_t body_have = request.size() >= (header_end + header_delim)
                                       ? request.size() - (header_end + header_delim)
                                       : 0;
                if (!have_content_length || body_have >= content_length) break;
                if (body_have > max_body) {
                    too_large = true;
                    break;
                }
            }
        }

        if (too_large) {
            api::error(new_socket, 413, "request too large");
            std::string m, p;
            best_effort_request_line(request, m, p);
            long ms = std::chrono::duration_cast<std::chrono::milliseconds>(
                          std::chrono::steady_clock::now() - req_start).count();
            api::log_access(m, p, "", ms);
            api::metrics_record(413);
            close(new_socket);
            continue;
        }

        // A request that never completed (headers or body) is either a stalled
        // client or one that hung up early: respond 408 and close (Task 7.2).
        bool incomplete = false;
        if (!headers_complete) {
            incomplete = true;
        } else if (have_content_length) {
            size_t body_have = request.size() >= (header_end + header_delim)
                                   ? request.size() - (header_end + header_delim)
                                   : 0;
            if (body_have < content_length) incomplete = true;
        }
        if (incomplete) {
            api::error(new_socket, 408, "request timeout");
            std::string m, p;
            best_effort_request_line(request, m, p);
            long ms = std::chrono::duration_cast<std::chrono::milliseconds>(
                          std::chrono::steady_clock::now() - req_start).count();
            api::log_access(m, p, "", ms);
            api::metrics_record(408);
            close(new_socket);
            continue;
        }

        if (!request.empty()) {
            
            std::string method, raw_path, body;
            size_t first_space = request.find(" ");
            if (first_space != std::string::npos) {
                method = request.substr(0, first_space);
                size_t second_space = request.find(" ", first_space + 1);
                if (second_space != std::string::npos) {
                    raw_path = request.substr(first_space + 1, second_space - (first_space + 1));
                }
            }
            size_t body_pos = request.find("\r\n\r\n");
            if (body_pos != std::string::npos) {
                body = request.substr(body_pos + 4);
            }

            // Drop any query string; routes only care about the path.
            std::string path = raw_path;
            size_t query_pos = path.find('?');
            if (query_pos != std::string::npos) path = path.substr(0, query_pos);

            std::string auth_token;
            size_t auth_pos = request.find("Authorization: Bearer ");
            if (auth_pos != std::string::npos) {
                size_t auth_end = request.find("\r\n", auth_pos);
                if (auth_end != std::string::npos) {
                    auth_token = request.substr(auth_pos + 22, auth_end - (auth_pos + 22));
                }
            }

            std::string client_ip = inet_ntoa(address.sin_addr);
            std::string user_agent;
            size_t ua_pos = request.find("User-Agent: ");
            if (ua_pos != std::string::npos) {
                size_t ua_end = request.find("\r\n", ua_pos);
                if (ua_end != std::string::npos) {
                    user_agent = request.substr(ua_pos + 12, ua_end - (ua_pos + 12));
                }
            }
            std::string host_hdr;
            size_t host_pos_hdr = request.find("Host: ");
            if (host_pos_hdr != std::string::npos) {
                size_t host_end_hdr = request.find("\r\n", host_pos_hdr);
                if (host_end_hdr != std::string::npos) {
                    host_hdr = request.substr(host_pos_hdr + 6, host_end_hdr - (host_pos_hdr + 6));
                    size_t cpos = host_hdr.find(':');
                    if (cpos != std::string::npos) host_hdr = host_hdr.substr(0, cpos);
                    for (char& c : host_hdr) c = static_cast<char>(tolower(static_cast<unsigned char>(c)));
                }
            }

            std::string engine_dir = api::engine_dir();
            std::string admin_dir = api::admin_dir();

            auto db = init_db();

            // Signed deploy webhook. It is authenticated by an HMAC signature
            // over "<timestamp>.<body>" (not by a session token), so it must be
            // handled before the session-authenticated API router.
            if (path == "/deploy" && method == "POST") {
                std::string output_root = engine_dir.empty() ? "" : engine_dir + "/output";
                deploy::handle_deploy(new_socket, request, body, output_root);
            } else if (path == "/healthz") {
                const char* ok = "HTTP/1.1 200 OK\r\nContent-Length: 2\r\nContent-Type: text/plain\r\n\r\nok";
                api::record_raw_response(200, 2);
                send(new_socket, ok, strlen(ok), 0);
            } else if (path == "/metrics") {
                std::string body = api::metrics_json();
                std::string res = "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: " + std::to_string(body.length()) + "\r\n\r\n" + body;
                api::record_raw_response(200, body.length());
                send(new_socket, res.c_str(), res.length(), 0);
            } else if (path.find("/api/applications") == 0) {
                auto db = init_db();
                User app_user{};
                if (!routes::auth_user(db, auth_token, app_user)) {
                    std::string res = "HTTP/1.1 401 Unauthorized\r\nContent-Length: 0\r\n\r\n";
                    api::record_raw_response(401, 0);
                    send(new_socket, res.c_str(), res.length(), 0);
                } else {
                    int user_id = app_user.id;
                    auto role = db.get<Role>(app_user.role_id);
                    bool is_admin = (role.name == "admin");

                    if (method == "GET") {
                        auto apps = is_admin 
                            ? db.get_all<Application>() 
                            : db.get_all<Application>(sqlite_orm::where(sqlite_orm::c(&Application::user_id) == user_id));
                        
                        json j_apps = json::array();
                        for (auto& app : apps) {
                            j_apps.push_back({{"id", app.id}, {"name", app.name}, {"domain", app.domain}, {"user_id", app.user_id}, {"created_at", app.created_at}});
                        }
                        std::string res_body = j_apps.dump();
                        std::string res = "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: " + std::to_string(res_body.length()) + "\r\n\r\n" + res_body;
                        api::record_raw_response(200, res_body.length());
                        send(new_socket, res.c_str(), res.length(), 0);
                    } else if (method == "POST") {
                        try {
                            auto payload = json::parse(body);
                            Application app{-1, payload.value("name", ""), payload.value("domain", ""), user_id, "2026-10-03"};
                            int app_id = db.insert(app);
                            std::string res_body = json{{"id", app_id}}.dump();
                            std::string res = "HTTP/1.1 201 Created\r\nContent-Type: application/json\r\nContent-Length: " + std::to_string(res_body.length()) + "\r\n\r\n" + res_body;
                            api::record_raw_response(201, res_body.length());
                            send(new_socket, res.c_str(), res.length(), 0);
                        } catch(...) {
                            std::string res = "HTTP/1.1 400 Bad Request\r\nContent-Length: 0\r\n\r\n";
                            api::record_raw_response(400, 0);
                            send(new_socket, res.c_str(), res.length(), 0);
                        }
                    } else if (method == "DELETE") {
                        // Very simple path parsing for id: /api/applications/123
                        try {
                            int app_id = std::stoi(path.substr(18));
                            if (is_admin) {
                                db.remove<Application>(app_id);
                            } else {
                                auto apps = db.get_all<Application>(sqlite_orm::where(sqlite_orm::c(&Application::id) == app_id && sqlite_orm::c(&Application::user_id) == user_id));
                                if (!apps.empty()) {
                                    db.remove<Application>(app_id);
                                }
                            }
                            std::string res = "HTTP/1.1 200 OK\r\nContent-Length: 0\r\n\r\n";
                            api::record_raw_response(200, 0);
                            send(new_socket, res.c_str(), res.length(), 0);
                        } catch(...) {
                            std::string res = "HTTP/1.1 400 Bad Request\r\nContent-Length: 0\r\n\r\n";
                            api::record_raw_response(400, 0);
                            send(new_socket, res.c_str(), res.length(), 0);
                        }
                    }
                }
            } else if (routes::handle_api(db, new_socket, method, path, body, auth_token, client_ip, user_agent)) {
                // handled by the API router
            } else if (path == "/privacy") {
                serve_static_file(new_socket, admin_dir + "/privacy.html");
            } else if (path.rfind("/site/", 0) == 0) {
                // Serve a generated user site by path (/site/<domain>/<rest>) so
                // it can be embedded in the dashboard iframe without Host tricks.
                std::string rest = path.substr(6);
                size_t slash = rest.find('/');
                std::string domain = (slash == std::string::npos) ? rest : rest.substr(0, slash);
                std::string sub = (slash == std::string::npos) ? "/index.html" : rest.substr(slash);
                if (engine_dir.empty() || !api::valid_domain(domain)) {
                    const char* not_found = "HTTP/1.1 404 Not Found\nContent-Length: 0\n\n";
                    api::record_raw_response(404, 0);
                    send(new_socket, not_found, strlen(not_found), 0);
                } else {
                    std::string resolved = api::safe_join(engine_dir + "/output", domain + sub);
                    serve_static_file(new_socket, resolved);
                }
            } else if (path.find("/admin") == 0) {
                if (path == "/admin") path = "/admin/index.html";
                std::string rel_path = path.substr(6); // remove /admin
                serve_static_file(new_socket, api::safe_join(admin_dir, rel_path));
            } else {
                std::string host;
                size_t host_pos = request.find("Host: ");
                if (host_pos != std::string::npos) {
                    size_t host_end = request.find("\r\n", host_pos);
                    if (host_end != std::string::npos) {
                        host = request.substr(host_pos + 6, host_end - (host_pos + 6));
                    }
                }
                
                if (path == "/") path = "/index.html";
                size_t colon_pos = host.find(":");
                if (colon_pos != std::string::npos) {
                    host = host.substr(0, colon_pos);
                }
                // Domains are stored lower case; normalize the Host header too.
                for (char& c : host) c = static_cast<char>(tolower(static_cast<unsigned char>(c)));

                // Resolve a user-bound custom domain to its site's generated output.
                std::string serve_domain = host;
                if (!host.empty()) {
                    auto bindings = db.get_all<CustomDomain>(
                        sqlite_orm::where(sqlite_orm::c(&CustomDomain::domain) == host));
                    if (!bindings.empty()) {
                        try {
                            serve_domain = db.get<UserSite>(bindings.front().site_id).domain;
                        } catch (...) {
                        }
                    }
                }

                std::string base_dir = engine_dir.empty()
                    ? std::string("/tmp/superserver_deploy/current/ai-landing-engine/output")
                    : engine_dir + "/output";
                std::string resolved = serve_domain.empty()
                    ? std::string("")
                    : api::safe_join(base_dir, serve_domain + path);
                serve_static_file(new_socket, resolved);
            }

            long latency_ms = std::chrono::duration_cast<std::chrono::milliseconds>(
                                  std::chrono::steady_clock::now() - req_start).count();
            api::log_access(method, path, host_hdr, latency_ms);
            api::metrics_record(api::last_response().status);
        }
        
        close(new_socket);
    }
}


int main() {
    load_dotenv("../../.env");

    // Task 1.2: Establish initial SQLite connection
    auto db = init_db();
    db.sync_schema();
    
    // Task 2.1: Run migrations
    std::string mig_dir = api::migrations_dir();
    if (!mig_dir.empty()) run_migrations(db, mig_dir);
    else std::cerr << "Warning: migrations directory not found" << std::endl;

    // Task 2.4: Run seeds
    std::string seed_dir = api::seeds_dir();
    if (!seed_dir.empty()) run_seeds(db, seed_dir);
    else std::cerr << "Warning: seeds directory not found" << std::endl;

    // LGPD retention: purge expired single-use password reset tokens.
    routes::run_retention(db);
    
    // Task 3.2: Implement super user seeding logic
    const char* admin_user = getenv("ADMIN_USERNAME");
    const char* admin_pass = getenv("ADMIN_PASSWORD");
    if (admin_user && admin_pass) {
        // Ensure 'admin' role exists
        auto roles = db.get_all<Role>(sqlite_orm::where(sqlite_orm::c(&Role::name) == "admin"));
        int admin_role_id = -1;
        if (roles.empty()) {
            admin_role_id = db.insert(Role{-1, "admin"});
        } else {
            admin_role_id = roles.front().id;
        }

        auto users = db.get_all<User>(sqlite_orm::where(sqlite_orm::c(&User::username) == std::string(admin_user)));
        if (users.empty()) {
            std::cout << "Seeding super user: " << admin_user << std::endl;
            std::string admin_salt = api::random_salt();
            User u{-1, admin_user, hash_password(admin_pass, admin_salt), admin_salt, admin_role_id, "",
                   api::now_string()};
            db.insert(u);
        } else {
            // Optional: update password if it changed?
        }
    }

    std::cout << "SQLite database connection established, schema synced, migrations and seeds run." << std::endl;

    int server_fd;
    struct sockaddr_in address;

    if ((server_fd = socket(AF_INET, SOCK_STREAM, 0)) == 0) {
        perror("socket failed");
        exit(EXIT_FAILURE);
    }

    int opt = 1;
    if (setsockopt(server_fd, SOL_SOCKET, SO_REUSEADDR | SO_REUSEPORT, &opt, sizeof(opt))) {
        perror("setsockopt");
        exit(EXIT_FAILURE);
    }

    // Allow the port to be overridden (useful for tests / multiple instances).
    int listen_port = PORT;
    if (const char* env_port = getenv("EDGE_PORT")) {
        int parsed = atoi(env_port);
        if (parsed > 0 && parsed < 65536) listen_port = parsed;
    }

    // Allow bind address to be configured (default 0.0.0.0 for transition; use
    // 127.0.0.1 behind TLS terminator). Task 5.1 (ops-foundation).
    std::string bind_addr = "0.0.0.0";
    if (const char* env_bind = getenv("EDGE_BIND")) {
        if (env_bind && env_bind[0] != '\0') {
            bind_addr = env_bind;
        }
    }

    address.sin_family = AF_INET;
    if (bind_addr == "127.0.0.1" || bind_addr == "localhost") {
        address.sin_addr.s_addr = inet_addr("127.0.0.1");
    } else {
        address.sin_addr.s_addr = INADDR_ANY;
    }
    address.sin_port = htons(listen_port);

    if (bind(server_fd, (struct sockaddr *)&address, sizeof(address)) < 0) {
        perror("bind failed");
        exit(EXIT_FAILURE);
    }

    if (listen(server_fd, 1024) < 0) {
        perror("listen");
        exit(EXIT_FAILURE);
    }

    std::cout << "Master listening on port " << listen_port << std::endl;

    // Shared metrics segment (Task 2.4): allocated before the fork so the
    // workers inherit the same mapping and increment the same counters.
    api::MetricsShared* metrics = api::metrics_create();
    api::metrics_bind(metrics);

    pid_t worker_pids[NUM_WORKERS];
    for (int i = 0; i < NUM_WORKERS; ++i) {
        pid_t pid = fork();
        if (pid == 0) {
            worker_process(server_fd, i);
            exit(0);
        }
        worker_pids[i] = pid;
    }

    while (true) {
        int status;
        pid_t wpid = waitpid(-1, &status, 0);
        if (wpid > 0) {
            std::cerr << "Worker " << wpid << " crashed/exited. Spawning new worker..." << std::endl;
            int slot = 0;
            for (int i = 0; i < NUM_WORKERS; ++i) {
                if (worker_pids[i] == wpid) { slot = i; break; }
            }
            api::metrics_set_worker(slot, 0);
            __atomic_add_fetch(&metrics->worker_restarts, 1ULL, __ATOMIC_RELAXED);
            pid_t pid = fork();
            if (pid == 0) {
                worker_process(server_fd, slot);
                exit(0);
            }
            worker_pids[slot] = pid;
        }
    }

    return 0;
}
