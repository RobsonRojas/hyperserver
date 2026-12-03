// Unit tests for host surface classification, reserved labels and route allowlists
// (openspec: add-host-based-routing, 1.3 and 2.5). Pure functions: no sockets, no database.

#include <cstdio>
#include <cstdlib>
#include <string>

#include "core/host_routing.h"

namespace {
int failures = 0;
#define EXPECT_TRUE(cond)                                                                  \
    do {                                                                                   \
        if (!(cond)) {                                                                     \
            std::fprintf(stderr, "%s:%d: expected true: %s\n", __FILE__, __LINE__, #cond); \
            ++failures;                                                                    \
        }                                                                                  \
    } while (0)
#define EXPECT_FALSE(cond) EXPECT_TRUE(!(cond))

using host_routing::Surface;
using namespace host_routing;

void reset_env() {
    unsetenv("PLATFORM_BASE_DOMAIN");
    unsetenv("ADMIN_HOST");
    unsetenv("USER_HOST");
    unsetenv("RESERVED_LABELS");
    unsetenv("HOST_ROUTING_ENFORCE");
}

void classification() {
    reset_env();
    EXPECT_TRUE(classify("admin.ideiasemacao.com.br") == Surface::Admin);
    EXPECT_TRUE(classify("usuario.ideiasemacao.com.br") == Surface::User);
    EXPECT_TRUE(classify("loja.ideiasemacao.com.br") == Surface::Site);
    EXPECT_TRUE(classify("example.com") == Surface::Site);
    EXPECT_TRUE(classify("") == Surface::Site);
    // Port, case and trailing dot are normalized.
    EXPECT_TRUE(classify("ADMIN.IdeiaSemAcao.com.br:443") == Surface::Admin);
    EXPECT_TRUE(classify("usuario.ideiasemacao.com.br.") == Surface::User);
    // A lookalike under a customer domain is a site.
    EXPECT_TRUE(classify("admin.example.com") == Surface::Site);
    EXPECT_TRUE(classify("x.admin.ideiasemacao.com.br") == Surface::Site);
}

void configuration() {
    reset_env();
    setenv("PLATFORM_BASE_DOMAIN", "Idea.Example", 1);
    EXPECT_TRUE(base_domain() == "idea.example");
    EXPECT_TRUE(admin_host() == "admin.idea.example");
    EXPECT_TRUE(classify("usuario.idea.example") == Surface::User);
    setenv("ADMIN_HOST", "painel-admin.other.com", 1);
    EXPECT_TRUE(classify("painel-admin.other.com") == Surface::Admin);
    reset_env();
    EXPECT_FALSE(enforce_enabled());
    setenv("HOST_ROUTING_ENFORCE", "true", 1);
    EXPECT_TRUE(enforce_enabled());
    reset_env();
}

void labels() {
    reset_env();
    EXPECT_TRUE(valid_label("loja"));
    EXPECT_TRUE(valid_label("a1-b2"));
    EXPECT_FALSE(valid_label(""));
    EXPECT_FALSE(valid_label("-x"));
    EXPECT_FALSE(valid_label("x-"));
    EXPECT_FALSE(valid_label("a.b"));
    EXPECT_FALSE(valid_label("Loja"));
    EXPECT_FALSE(valid_label(std::string(64, 'a')));
    EXPECT_TRUE(is_reserved_label("admin"));
    EXPECT_TRUE(is_reserved_label("USUARIO"));
    EXPECT_TRUE(is_reserved_label("www"));
    EXPECT_FALSE(is_reserved_label("loja"));
    setenv("RESERVED_LABELS", "promo, blog", 1);
    EXPECT_TRUE(is_reserved_label("blog"));
    EXPECT_TRUE(is_reserved_label("promo"));
    reset_env();
}

void platform_labels() {
    reset_env();
    EXPECT_TRUE(platform_label("loja.ideiasemacao.com.br") == "loja");
    EXPECT_TRUE(platform_label("Loja.ideiasemacao.com.br:8080") == "loja");
    EXPECT_TRUE(platform_label("ideiasemacao.com.br").empty());
    EXPECT_TRUE(platform_label("a.b.ideiasemacao.com.br").empty());
    EXPECT_TRUE(platform_label("loja.example.com").empty());
    EXPECT_TRUE(platform_domain("Loja") == "loja.ideiasemacao.com.br");
}

void routes() {
    // Admin path on a site host, site content on panel hosts, admin API on the user host.
    EXPECT_FALSE(route_allowed(Surface::Site, "/admin/"));
    EXPECT_FALSE(route_allowed(Surface::Site, "/admin"));
    EXPECT_FALSE(route_allowed(Surface::Site, "/api/admin/plans"));
    EXPECT_FALSE(route_allowed(Surface::Site, "/api/me"));
    EXPECT_FALSE(route_allowed(Surface::Site, "/site-preview/abc"));
    EXPECT_FALSE(route_allowed(Surface::Site, "/site/example.com/"));
    EXPECT_TRUE(route_allowed(Surface::Site, "/"));
    EXPECT_TRUE(route_allowed(Surface::Site, "/index.html"));
    EXPECT_TRUE(route_allowed(Surface::Site, "/forms/abc"));
    // the e-signature button works from a site's own host; the provider webhook and the rest of /api/ do not
    EXPECT_TRUE(route_allowed(Surface::Site, "/api/esign/meu-site-u1/token"));
    EXPECT_TRUE(route_allowed(Surface::Site, "/api/esign/meu-site-u1/request"));
    EXPECT_TRUE(route_allowed(Surface::Site, "/api/esign/meu-site-u1/document.0123"));
    EXPECT_TRUE(route_allowed(Surface::Site, "/api/esign/meu-site-u1/upload.0123"));
    EXPECT_FALSE(route_allowed(Surface::Site, "/api/esign/webhook/meu-site-u1/abcd"));
    EXPECT_FALSE(route_allowed(Surface::Site, "/api/esign"));
    EXPECT_FALSE(route_allowed(Surface::Site, "/api/esigns/x"));
    EXPECT_FALSE(route_allowed(Surface::Site, "/api/esign/../me"));
    EXPECT_TRUE(route_allowed(Surface::Site, "/abuse/report"));
    EXPECT_TRUE(route_allowed(Surface::Site, "/privacy"));

    EXPECT_FALSE(route_allowed(Surface::User, "/api/admin/plans"));
    EXPECT_FALSE(route_allowed(Surface::User, "/api/admin"));
    EXPECT_TRUE(route_allowed(Surface::User, "/api/me"));
    EXPECT_TRUE(route_allowed(Surface::User, "/"));
    EXPECT_TRUE(route_allowed(Surface::User, "/site/example.com/"));
    EXPECT_FALSE(route_allowed(Surface::User, "/index.html"));
    EXPECT_FALSE(route_allowed(Surface::User, "/forms/abc"));
    EXPECT_TRUE(route_allowed(Surface::User, "/abuse/report"));
    EXPECT_TRUE(route_allowed(Surface::Admin, "/abuse/report"));

    EXPECT_TRUE(route_allowed(Surface::Admin, "/api/admin/plans"));
    EXPECT_TRUE(route_allowed(Surface::Admin, "/admin/index.html"));
    EXPECT_FALSE(route_allowed(Surface::Admin, "/index.html"));
}

void token_surface() {
    set_request_surface("");
    EXPECT_TRUE(token_surface_ok("admin"));  // host routing off: nothing is checked
    set_request_surface("user");
    EXPECT_TRUE(token_surface_ok("user"));
    EXPECT_FALSE(token_surface_ok("admin"));
    EXPECT_TRUE(token_surface_ok(""));       // issued before surface binding
    set_request_surface("admin");
    EXPECT_FALSE(token_surface_ok("user"));
    EXPECT_TRUE(token_surface_ok("admin"));
    set_request_surface("site");
    EXPECT_FALSE(token_surface_ok("admin"));
    set_request_surface("");
}
}  // namespace

int main() {
    classification();
    configuration();
    labels();
    platform_labels();
    routes();
    token_surface();
    if (failures == 0) std::printf("host_routing: all tests passed\n");
    return failures == 0 ? 0 : 1;
}
