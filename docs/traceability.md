# Rastreabilidade: requirements, código e testes

Cada requirement de `openspec/specs/**` que é criado ou alterado por uma mudança precisa de
uma linha nesta tabela. A checagem roda em `ops/check_traceability.py`, na CI, e falha se
faltar entrada.

## Processo

1. Ao criar ou alterar um requirement, adicione uma linha abaixo com o nome exato do
   requirement, a mudança que o introduziu, o código principal e os testes que o cobrem.
2. Rode `python3 ops/check_traceability.py HEAD~1` localmente antes do commit.
3. No release, a checagem é repetida e registrada no log da CI. Requirement sem teste
   correspondente impede o release.

## Tabela

| Requirement | Mudança | Código | Testes |
| --- | --- | --- | --- |
| Host Routing and TLS Termination | harden-edge-security-p0 (corrigido em productionize-runtime-p1) | `edge-host/src/main.cpp` | `tests/test_platform_api.py` |
| Security Response Headers | harden-edge-security-p0 | `edge-host/src/api.h` (`send_response`) | `tests/test_edge_hardening.py` |
| HTTP Request Parsing Compatibility | harden-edge-security-p0 | `edge-host/src/http_request.h` | `edge-host/tests/test_http_request.cpp`, `tests/test_edge_hardening.py` |
| Shell-Free Engine Execution | harden-edge-security-p0 | `edge-host/src/api.h` (`run_process`) | `edge-host/tests/test_run_process.cpp` |
| Signed Deploy Webhook | harden-edge-security-p0 | `edge-host/src/deploy.h` | `tests/test_platform_api.py`, `tests/test_edge_hardening.py` |
| Domain Ownership Verification | harden-edge-security-p0 | `edge-host/src/domain_verify.h`, `edge-host/src/routes.h` | `tests/test_platform_api.py`, `edge-host/tests/test_domain_verify.cpp` |
| www alias for custom domains | add-www-alias-for-custom-domains | `edge-host/src/domain_verify.h`, `edge-host/src/routes.h`, `edge-host/src/main.cpp` | `edge-host/tests/test_domain_verify.cpp` |
| Administrative Verification Override | harden-edge-security-p0 | `edge-host/src/routes.h` | `tests/test_platform_api.py` |
| Structured Content Editing | add-site-content-editor | `ai-landing-engine/content_api.py`, `edge-host/src/routes.h` | `tests/test_content_editor.py`, `ai-landing-engine/tests/test_content_api.py`, `tests/browser/` |
| Field-Level Validation and Error Reporting | add-site-content-editor | `ai-landing-engine/content_api.py` | `ai-landing-engine/tests/test_content_api.py` |
| Preview and Selective Re-render | add-site-content-editor | `ai-landing-engine/content_api.py` (`affected_pages`) | `ai-landing-engine/tests/test_content_contract.py`, `tests/test_content_editor.py` |
| Concurrent Edit Protection | add-site-content-editor | `edge-host/src/routes.h` (`handle_content_put`) | `tests/test_content_editor.py` |
| Content Change Audit Trail | add-site-content-editor | `edge-host/src/routes.h` | `tests/test_content_editor.py` |
| Editor Works Without the AI Agent | add-site-content-editor | `edge-host/src/routes.h` | `tests/test_content_editor.py` (LLM_ENABLED=false) |
| Create Site Flow | fix-create-site-route | `admin-panel/index.html` (`route`) | `tests/browser/create_site_check.mjs` |
| Verified Activation | add-auto-deploy-on-main | `ops/deploy-release.sh` | `tests/deploy/test_deploy_release.py` |
| Rollback | add-auto-deploy-on-main | `ops/rollback.sh`, `ops/deploy-release.sh` | `tests/deploy/test_deploy_release.py` |
| Deploy On Main | add-auto-deploy-on-main | `.github/workflows/deploy.yml` | `tests/deploy/test_workflow.py` |
| Single Deploy At A Time | add-auto-deploy-on-main | `.github/workflows/deploy.yml` (`concurrency`) | `tests/deploy/test_workflow.py` |
| Secrets Stay On The Server | add-auto-deploy-on-main | `ops/deploy-release.sh` | `tests/deploy/test_deploy_release.py` |
| JSON Schema Validation | productionize-runtime-p1 (corrigido) | `ai-landing-engine/content_api.py`, `ai-landing-engine/site_agent.py` | `ai-landing-engine/tests/test_content_api.py` |
| Fetch Public Page Under Safety Limits | add-site-migration-import | `edge-host/src/import_fetch.h` | `edge-host/tests/test_import_fetch.cpp`, `tests/test_site_import.py` |
| Analyse And Map Content To A Template | add-site-migration-import | `ai-landing-engine/site_import.py`, `edge-host/src/routes.h` (`handle_import_preview`) | `ai-landing-engine/tests/test_site_import.py`, `tests/test_site_import.py` |
| Confirm Before Creating | add-site-migration-import | `edge-host/src/routes.h` (`handle_import_create`) | `tests/test_site_import.py` |
| Imported Site Is Ordinary And Self-Contained | add-site-migration-import | `ai-landing-engine/site_import.py` (`create`), `edge-host/src/routes.h` | `tests/test_site_import.py` |
| Import Rate Limit | add-site-migration-import | `edge-host/src/routes.h` (`handle_import_preview`) | `tests/test_site_import.py` (`SiteImportRateLimitTests`) |
| Migrate Site From URL Option | add-site-migration-import | `admin-panel/index.html` (Migrar site) | `tests/test_site_import.py` |
| Administrative Access Audit | add-compliance-and-abuse | `edge-host/src/routes.h` (`handle_case_detail`, `handle_moderation_audit`), `edge-host/src/abuse.h` | `tests/test_abuse.py` |
| Documented Legal Basis Per Purpose | add-compliance-and-abuse | `ops/privacy/ropa.yaml` | documento revisado manualmente (sem teste automatizado) |
| Incident Response and Notification | add-compliance-and-abuse | `edge-host/src/routes.h` (`handle_incident_*`), `ops/privacy/INCIDENT.md` | `tests/test_abuse.py` |
| Password Reset Token Storage and Expiry | harden-edge-security-p0 | `edge-host/src/routes.h` (recuperação de senha) | `tests/test_platform_api.py` |
| Records of Processing Activities | add-compliance-and-abuse | `ops/privacy/ropa.yaml` | documento revisado manualmente (sem teste automatizado) |
| SEO and Lead Capture Artifacts at Render | add-growth-features | `ai-landing-engine/seo.py`, `ai-landing-engine/lead_form.py`, `ai-landing-engine/site_render.py` | `ai-landing-engine/tests/test_seo.py`, `ai-landing-engine/tests/test_lead_form.py` |
| Subprocessor Management and Data Processing Agreements | add-compliance-and-abuse | `ops/privacy/subprocessors.yaml`, `edge-host/src/routes.h` (`handle_subprocessors`, `handle_dpa_accept`) | `tests/test_abuse.py` |
| Pages have no serious accessibility violations | add-automated-accessibility-checks | `tests/browser/a11y_check.mjs` | `tests/browser/a11y_check.mjs` |
| Exceptions are explicit | add-automated-accessibility-checks | `tests/browser/a11y_check.mjs` | `tests/browser/a11y_check.mjs` |
| Billing and growth flows expose metrics | add-billing-and-growth-observability | `edge-host/src/api.h` (`flow_add`), `edge-host/src/stripe.h` (`flow_gauges`) | `tests/test_stripe.py`, `tests/test_site_report.py` |
| Stale flows are detectable | add-billing-and-growth-observability | `edge-host/src/api.h` (`flow_add`), `edge-host/src/stripe.h` (`flow_gauges`) | `tests/test_stripe.py`, `tests/test_site_report.py` |
| Provider-calling routes are rate limited | limit-rate-on-billing-and-settings-endpoints | `edge-host/src/routes.h` (`billing_rate_ok`, `settings_rate_ok`) | `tests/test_stripe.py` |
| Re-rendering routes are rate limited | limit-rate-on-billing-and-settings-endpoints | `edge-host/src/routes.h` (`billing_rate_ok`, `settings_rate_ok`) | `tests/test_stripe.py` |
| Deployment check validates payments configuration | add-stripe-readiness-checks | `ops/verify_payments.py`, `ai-landing-engine/stripe_client.py` (`check`) | `tests/test_payments_verify.py`, `tests/contract/test_stripe_contract.py` |
| Provider contract tests are available | add-stripe-readiness-checks | `ops/verify_payments.py`, `ai-landing-engine/stripe_client.py` (`check`) | `tests/test_payments_verify.py`, `tests/contract/test_stripe_contract.py` |
| Marketing pages only on platform hosts | fix-platform-pages-on-customer-domains | `edge-host/src/growth.h` (`host_serves_own_site`), `edge-host/src/main.cpp` | `tests/test_segment_pages.py` |
| Refund reverses the reward | complete-referral-lifecycle | `edge-host/src/growth.h` (`reverse_referral`, `resolve_review`, `flag_shared_card`) | `tests/test_referral.py` |
| Administrators resolve flagged referrals | complete-referral-lifecycle | `edge-host/src/growth.h` (`reverse_referral`, `resolve_review`, `flag_shared_card`) | `tests/test_referral.py` |
| Shared card is a fraud signal | complete-referral-lifecycle | `edge-host/src/growth.h` (`reverse_referral`, `resolve_review`, `flag_shared_card`) | `tests/test_referral.py` |
| Reports include every day of the month | fix-monthly-report-last-day-data | `edge-host/src/reports.h` (`summarize`) | `tests/test_site_report.py` |
| Unsubscribe requires a deliberate action | fix-report-unsubscribe-prefetch | `edge-host/src/routes.h` (`handle_report_unsubscribe`), `ai-landing-engine/mailer.py` | `tests/test_site_report.py` |
| One-click header | fix-report-unsubscribe-prefetch | `edge-host/src/routes.h` (`handle_report_unsubscribe`), `ai-landing-engine/mailer.py` | `tests/test_site_report.py` |
| Responsive by default in generated sites | add-native-responsive-layouts | `ai-landing-engine/base.css`, `ai-landing-engine/site_render.py`, `admin-panel/index.html` | `ai-landing-engine/tests/test_responsive_base.py`, `tests/browser/responsive_check.mjs` |
| Adaptive navigation and content blocks | add-native-responsive-layouts | `ai-landing-engine/base.css`, `ai-landing-engine/site_render.py`, `admin-panel/index.html` | `ai-landing-engine/tests/test_responsive_base.py`, `tests/browser/responsive_check.mjs` |
| Injected elements adapt | add-native-responsive-layouts | `ai-landing-engine/base.css`, `ai-landing-engine/site_render.py`, `admin-panel/index.html` | `ai-landing-engine/tests/test_responsive_base.py`, `tests/browser/responsive_check.mjs` |
| Responsive management panel | add-native-responsive-layouts | `ai-landing-engine/base.css`, `ai-landing-engine/site_render.py`, `admin-panel/index.html` | `ai-landing-engine/tests/test_responsive_base.py`, `tests/browser/responsive_check.mjs` |
| Automated width verification | add-native-responsive-layouts | `ai-landing-engine/base.css`, `ai-landing-engine/site_render.py`, `admin-panel/index.html` | `ai-landing-engine/tests/test_responsive_base.py`, `tests/browser/responsive_check.mjs` |
| Badge on eligible sites | add-powered-by-badge | `ai-landing-engine/badge.py`, `edge-host/src/growth.h` | `ai-landing-engine/tests/test_badge.py`, `tests/test_badge.py` |
| Badge follows plan changes | add-powered-by-badge | `ai-landing-engine/badge.py`, `edge-host/src/growth.h` | `ai-landing-engine/tests/test_badge.py`, `tests/test_badge.py` |
| Referral link and safe markup | add-powered-by-badge | `ai-landing-engine/badge.py`, `edge-host/src/growth.h` | `ai-landing-engine/tests/test_badge.py`, `tests/test_badge.py` |
| Site settings are read without rendering | reduce-site-screen-load-cost | `edge-host/src/routes.h` (`handle_site_settings`) | `tests/test_tracking.py` |
| Stored copy stays consistent | reduce-site-screen-load-cost | `edge-host/src/routes.h` (`handle_site_settings`) | `tests/test_tracking.py` |
| Identifier-only configuration | add-tracking-integrations-and-seo | `ai-landing-engine/tracking.py`, `edge-host/src/routes.h` (`handle_site_tracking`) | `ai-landing-engine/tests/test_tracking.py`, `tests/test_tracking.py`, `tests/browser/tracking_check.mjs` |
| Consent before tracking | add-tracking-integrations-and-seo | `ai-landing-engine/tracking.py`, `edge-host/src/routes.h` (`handle_site_tracking`) | `ai-landing-engine/tests/test_tracking.py`, `tests/test_tracking.py`, `tests/browser/tracking_check.mjs` |
| Basic events | add-tracking-integrations-and-seo | `ai-landing-engine/tracking.py`, `edge-host/src/routes.h` (`handle_site_tracking`) | `ai-landing-engine/tests/test_tracking.py`, `tests/test_tracking.py`, `tests/browser/tracking_check.mjs` |
| Owner control and safety | add-tracking-integrations-and-seo | `ai-landing-engine/tracking.py`, `edge-host/src/routes.h` (`handle_site_tracking`) | `ai-landing-engine/tests/test_tracking.py`, `tests/test_tracking.py`, `tests/browser/tracking_check.mjs` |
| Resolve the account from any identifier in the event | fix-stripe-webhook-event-ordering | `edge-host/src/stripe.h` (`process_event`, `retry_pending`) | `tests/test_stripe.py` |
| Unresolved events stay pending | fix-stripe-webhook-event-ordering | `edge-host/src/stripe.h` (`process_event`, `retry_pending`) | `tests/test_stripe.py` |
| Consent is per site | fix-tracking-consent-scope-per-site | `ai-landing-engine/tracking.py` (loader) | `ai-landing-engine/tests/test_tracking.py`, `tests/browser/tracking_check.mjs` |
| Owner shares from the panel | add-whatsapp-share | `ai-landing-engine/share.py`, `admin-panel/index.html` | `ai-landing-engine/tests/test_share.py`, `tests/test_share.py`, `tests/browser/subscriptions_check.mjs` |
| Optional visitor share button | add-whatsapp-share | `ai-landing-engine/share.py`, `admin-panel/index.html` | `ai-landing-engine/tests/test_share.py`, `tests/test_share.py`, `tests/browser/subscriptions_check.mjs` |
| Referral link is explicit | add-whatsapp-share | `ai-landing-engine/share.py`, `admin-panel/index.html` | `ai-landing-engine/tests/test_share.py`, `tests/test_share.py`, `tests/browser/subscriptions_check.mjs` |
| Safe message | add-whatsapp-share | `ai-landing-engine/share.py`, `admin-panel/index.html` | `ai-landing-engine/tests/test_share.py`, `tests/test_share.py`, `tests/browser/subscriptions_check.mjs` |
| Uploaded Site Customizer Mapping | map-uploaded-sites-to-customizer | `ai-landing-engine/site_agent.py`, `edge-host/src/routes.h` | `ai-landing-engine/tests/test_uploaded_static_agent.py`, `tests/test_site_upload.py`, `tests/test_platform_api.py` |
| Static Customizer Inventory | map-uploaded-sites-to-customizer | `ai-landing-engine/site_agent.py`, `edge-host/src/routes.h` | `ai-landing-engine/tests/test_uploaded_static_agent.py`, `tests/test_site_upload.py`, `tests/test_platform_api.py` |
| Explicit Customizer Routing | map-uploaded-sites-to-customizer | `ai-landing-engine/site_agent.py`, `edge-host/src/routes.h` | `ai-landing-engine/tests/test_uploaded_static_agent.py`, `tests/test_site_upload.py`, `tests/test_platform_api.py` |
| www DNS check | add-www-alias-for-custom-domains | `edge-host/src/routes.h` (`handle_domain_www_check`), `admin-panel/index.html` | `edge-host/tests/test_domain_verify.cpp` |
| Batch cost forecast | add-pseo-cost-calculator | `pseo/src/main.cpp` (`estimate`), `pseo/src/pipeline.h` (`estimate_batch`) | `pseo/tests/test_pipeline.cpp` |
| Token price resolution | add-pseo-cost-calculator | `pseo/src/price.h` | `pseo/tests/test_price.cpp` |
| Price provenance | add-pseo-cost-calculator | `pseo/src/price.h` (`describe_price`, `price_warning`), `pseo/src/main.cpp` | `pseo/tests/test_price.cpp` |
| Consistent cost cap | add-pseo-cost-calculator | `pseo/src/pipeline.h`, `pseo/src/price.h` | `pseo/tests/test_pipeline.cpp`, `pseo/tests/test_price.cpp` |
| Token accounting in generation | add-pseo-cost-calculator | `pseo/src/pipeline.h`, `pseo/src/main.cpp` | `pseo/tests/test_pipeline.cpp` |
| Escolha do provedor por site | add-e-signature-providers | `edge-host/src/esign.h`, `edge-host/src/esign_routes.h`, `edge-host/src/core/esign_state.h` | `tests/test_esign.py`, `edge-host/tests/test_esign_state.cpp` |
| Credenciais protegidas | add-e-signature-providers | `edge-host/src/esign.h`, `edge-host/src/crm.h` (rotação e apagar o site) | `tests/test_esign.py` |
| Solicitação de assinatura | add-e-signature-providers | `edge-host/src/esign_routes.h`, `edge-host/src/esign.h` (`zapsign_call`), `edge-host/src/esign_http.h` | `tests/test_esign.py`, `edge-host/tests/test_esign_provider.cpp` |
| Clicksign | add-e-signature-providers | `edge-host/src/esign_routes.h`, `edge-host/src/esign.h` (`clicksign_call`), `edge-host/src/esign_http.h` | `tests/test_esign.py`, `edge-host/tests/test_esign_provider.cpp` |
| D4Sign | add-e-signature-providers | `edge-host/src/esign_routes.h`, `edge-host/src/esign.h` (`d4sign_call`), `edge-host/src/esign_http.h` | `tests/test_esign.py`, `edge-host/tests/test_esign_provider.cpp` |
| Autentique | add-e-signature-providers | `edge-host/src/esign_routes.h`, `edge-host/src/esign.h` (`autentique_call`), `edge-host/src/esign_http.h` | `tests/test_esign.py`, `edge-host/tests/test_esign_provider.cpp` |
| DocuSign | add-e-signature-providers | `edge-host/src/esign_routes.h`, `edge-host/src/esign.h` (`docusign_call`), `edge-host/src/esign_http.h` | `tests/test_esign.py`, `edge-host/tests/test_esign_provider.cpp` |
| gov.br em modo manual | add-e-signature-providers | `edge-host/src/esign_routes.h` (`esign_govbr_step`), `edge-host/src/esign.h` (`govbr_call`), `edge-host/src/core/esign_provider.h` (`pdf_has_digital_signature`) | `tests/test_esign.py`, `edge-host/tests/test_esign_provider.cpp` |
| Estados da solicitação | add-e-signature-providers | `edge-host/src/core/esign_state.h`, `edge-host/src/esign.h` (`set_state`) | `edge-host/tests/test_esign_state.cpp`, `tests/test_esign.py` |
| Webhook autêntico e idempotente | add-e-signature-providers | `edge-host/src/esign_routes.h` (`handle_esign_webhook`, `esign_reconcile`) | `tests/test_esign.py` |
| Documento assinado no CRM | add-e-signature-providers | `edge-host/src/esign_routes.h` (`esign_collect`) | `tests/test_esign.py` |
| Retenção e exclusão | add-e-signature-providers | `edge-host/src/crm.h` (`delete_ids`, `erase_site`) | `tests/test_esign.py` |
| Documento do site | add-e-signature-providers | `edge-host/src/esign_routes.h` (`esign_document_route`), `edge-host/src/esign.h` | `tests/test_esign.py`, `tests/test_crm_panel.py` |
| Pedido público de assinatura | add-e-signature-providers | `edge-host/src/esign_routes.h` (`handle_esign_public`), `edge-host/src/routes.h` | `tests/test_esign.py` |
| Gestão no painel | add-e-signature-providers | `admin-panel/index.html`, `edge-host/src/crm_routes.h` | `tests/test_crm_panel.py` |
| Botão padronizado | add-e-signature-providers | `ai-landing-engine/esign_button.py`, `ai-landing-engine/site_render.py` | `ai-landing-engine/tests/test_esign_button.py`, `tests/test_esign.py` |
| Abrir o assinador | add-e-signature-providers | `ai-landing-engine/esign.js` | `tests/test_esign.py` (Chrome), `ai-landing-engine/tests/test_esign_button.py` |
| Botão indisponível sem provedor | add-e-signature-providers | `ai-landing-engine/esign_button.py` | `ai-landing-engine/tests/test_esign_button.py`, `tests/test_esign.py` |
| Inserção em páginas | add-e-signature-providers | `ai-landing-engine/esign_button.py`, `edge-host/src/esign_routes.h` (`esign_publish`) | `ai-landing-engine/tests/test_esign_button.py`, `tests/test_esign.py` |
| Owner Button As Signature Trigger | esign-trigger-on-existing-button | `ai-landing-engine/esign_button.py`, `ai-landing-engine/esign.js` | `tests/test_esign.py`, `ai-landing-engine/tests/test_esign_button.py` |
| Signature Prefill Tool | ai-esign-prefill-tool-and-honest-noop | `ai-landing-engine/llm_adapter.py`, `ai-landing-engine/site_agent.py`, `ai-landing-engine/esign.js` | `ai-landing-engine/tests/test_uploaded_static_agent.py`, `ai-landing-engine/tests/test_llm_adapter.py` |
| Prefill From Several Candidate Fields | ai-esign-prefill-tool-and-honest-noop | `ai-landing-engine/esign.js`, `ai-landing-engine/site_agent.py` | `tests/test_esign.py`, `ai-landing-engine/tests/test_uploaded_static_agent.py` |
| Signature Context in the Inventory | ai-esign-prefill-tool-and-honest-noop | `ai-landing-engine/site_fields.py` | `ai-landing-engine/tests/test_site_fields.py`, `ai-landing-engine/tests/test_large_upload_editing.py` |
| Honest Not-Understood Message | ai-esign-prefill-tool-and-honest-noop | `ai-landing-engine/site_agent.py`, `ai-landing-engine/llm_adapter.py` | `ai-landing-engine/tests/test_uploaded_static_agent.py` |
| Password visibility toggle | add-show-password-toggle | `admin-panel/index.html` | `tests/browser/password_toggle_check.mjs` |
| Locate the Target Text in Large Files | ai-locate-text-in-large-files | `ai-landing-engine/site_locate.py`, `ai-landing-engine/llm_adapter.py` | `ai-landing-engine/tests/test_site_locate.py`, `ai-landing-engine/tests/test_large_upload_editing.py` |
| Unambiguous Replacement in Uploaded Files | ai-locate-text-in-large-files | `ai-landing-engine/site_agent.py` (`replace_in_uploaded_file`) | `ai-landing-engine/tests/test_large_upload_editing.py`, `ai-landing-engine/tests/test_uploaded_static_agent.py` |
| Honest Answer When Nothing Is Found | ai-locate-text-in-large-files | `ai-landing-engine/site_agent.py` (`noop_error`, `_uploaded_noop`) | `ai-landing-engine/tests/test_large_upload_editing.py` |
| Editor Applies Only to Sites With Structured Content | fix-content-editor-on-uploaded-sites | `edge-host/src/routes.h` (`reply_no_structured_content`), `ai-landing-engine/content_api.py` | `tests/test_content_editor.py`, `ai-landing-engine/tests/test_content_api.py` |
| Panel Offers Only the Edit Paths That Apply | fix-content-editor-on-uploaded-sites | `admin-panel/index.html` | `tests/browser/content_editor_check.mjs` |
| Accurate Unavailability Reason | fix-site-agent-availability-and-layout | `ai-landing-engine/llm_adapter.py` (`_http_failure`), `admin-panel/index.html` | `ai-landing-engine/tests/test_llm_adapter.py`, `tests/browser/agent_check.mjs` |
| AI Health Check for Operators | fix-site-agent-availability-and-layout | `ops/check-llm.sh` | `tests/deploy/test_check_llm.py` |
| Agent Area Beside the Site Preview | fix-site-agent-availability-and-layout | `admin-panel/index.html` | `tests/browser/agent_check.mjs` |
| Sign the Document Sent by the Page | esign-sign-page-document | `edge-host/src/esign_routes.h` (`esign_page_document`) | `tests/test_esign.py`, `tests/test_desmultado_page.py` |
| Abuse Limits on the Document Route | esign-sign-page-document | `edge-host/src/esign_routes.h` (`esign_token_ok`, `esign_hourly_capped`, `esign_docx_looks_valid`) | `tests/test_esign.py` |
| Page Data Stays in the Site CRM | esign-sign-page-document | `edge-host/src/esign_routes.h` (`esign_page_data_text`) | `tests/test_esign.py` |
| Document per Request | esign-sign-page-document | `edge-host/src/esign_routes.h` (`esign_start`) | `tests/test_esign.py` |
| Document Types per Provider | esign-sign-page-document | `edge-host/src/esign.h` (`doc_type`) | `tests/test_esign.py` |
| Signature Endpoint in the Inventory | esign-sign-page-document | `ai-landing-engine/site_fields.py` (`esign_context`) | `ai-landing-engine/tests/test_site_fields.py` |
| Clear Answer About the Trigger Marker | esign-sign-page-document | `ai-landing-engine/llm_adapter.py`, `ai-landing-engine/esign_button.py` | `ai-landing-engine/tests/test_agent_loop.py` |
| Visitor Attachments Go to the CRM Record | esign-document-templates-and-automations | `edge-host/src/esign_routes.h` (`esign_page_attachments`, `esign_page_document`), `edge-host/src/api.h` (`max_body_bytes_for`) | `tests/test_esign.py` (138-144) |
| Owner-Managed Document Templates | esign-document-templates-and-automations | `edge-host/src/esign_routes.h` (`esign_templates_route`), `ai-landing-engine/esign_templates.py`, `admin-panel/index.html` | `tests/test_esign.py` (145-146), `ai-landing-engine/tests/test_esign_templates.py`, `tests/test_crm_panel.py` |
| Public Template Delivery | esign-document-templates-and-automations | `edge-host/src/esign_routes.h` (`esign_template_public`) | `tests/test_esign.py` (147) |
| Generic Form Built from the Template | esign-document-templates-and-automations | `ai-landing-engine/esign-form.js`, `ai-landing-engine/esign_button.py` | `tests/test_esign.py` (148-150) |
| Starter Template Library | esign-document-templates-and-automations | `ai-landing-engine/esign_templates.py` (`LIBRARY`) | `ai-landing-engine/tests/test_esign_templates.py`, `tests/test_esign.py` (145) |
| Filled Document Is Validated by the Server | esign-document-templates-and-automations | `edge-host/src/esign_routes.h` (`esign_page_document`, `esign_docx_looks_valid`) | `tests/test_esign.py` (117-126, 148) |
| Every Webhook Delivery Is Recorded | esign-document-templates-and-automations | `edge-host/src/esign_routes.h` (`esign_webhook_note`), `edge-host/migrations/039_esign_webhook_stats.sql` | `tests/test_esign.py` (33b, 33c) |
| State Is Confirmed with the Provider | esign-document-templates-and-automations | `edge-host/src/esign_routes.h` (`handle_esign_webhook`) | `tests/test_esign.py` (08, 33d) |
| Idempotent and Order-Safe Handling | esign-document-templates-and-automations | `edge-host/src/esign.h` (`set_state`), `edge-host/src/esign_routes.h` | `tests/test_esign.py` (33b, 33d, 152) |
| Webhook Address Is Shown and Checked | esign-document-templates-and-automations | `edge-host/src/esign_routes.h` (`esign_webhook_status`, `esign_register_webhook`), `admin-panel/index.html` | `tests/test_esign.py` (33e, 33f), `tests/test_crm_panel.py` |
| Provider-Specific Delivery Rules | esign-document-templates-and-automations | `edge-host/src/esign_routes.h` (`esign_webhook_retries_on_error`), `admin-panel/index.html` (notes per provider) | `tests/test_esign.py` (09, 33) |
| Refusal and Expiry Are Handled Like Signature | esign-document-templates-and-automations | `edge-host/src/esign_routes.h`, `edge-host/src/esign_automation.h` | `tests/test_esign.py` (33d, 153) |
| Automations Triggered by State Changes | esign-document-templates-and-automations | `edge-host/src/esign_automation.h` (`run`, `claim`) | `tests/test_esign.py` (152, 155) |
| Notify by E-mail | esign-document-templates-and-automations | `edge-host/src/esign_automation.h` (`do_email`) | `tests/test_esign.py` (152, 153, 158) |
| Move the Record to a Stage | esign-document-templates-and-automations | `edge-host/src/esign_automation.h` (`do_stage`) | `tests/test_esign.py` (152, 153) |
| Next Step Through an Outbound Call | esign-document-templates-and-automations | `edge-host/src/esign_automation.h` (`do_call`), `edge-host/src/esign_http.h` | `tests/test_esign.py` (154, 155) |
| Reminders for Unsigned Requests | esign-document-templates-and-automations | `edge-host/src/esign_automation.h` (`remind_due`), `edge-host/src/esign_routes.h` (`esign_unsubscribe`) | `tests/test_esign.py` (156, 157) |
| Automation Settings and History | esign-document-templates-and-automations | `edge-host/src/esign_routes.h` (`esign_automations_route`), `admin-panel/index.html` | `tests/test_esign.py` (151), `tests/test_crm_panel.py` |
| Signature Notices Carry Minimal Content | esign-document-templates-and-automations | `edge-host/src/esign_automation.h` (`do_email`, `remind_due`) | `tests/test_esign.py` (152, 156, 158) |
| Inventário dos modelos e das ligações | ai-edit-reaches-desmultado-quality | `ai-landing-engine/esign_wiring.py` (`describe`), `ai-landing-engine/site_fields.py` (`esign_context`), `edge-host/src/esign.h` (`templates_for_engine`) | `ai-landing-engine/tests/test_wiring_tools.py`, `tests/test_agent_loop_edge.py` |
| Ligar campos da página aos marcadores do modelo | ai-edit-reaches-desmultado-quality | `ai-landing-engine/site_wiring.py` (`set_binding`), `ai-landing-engine/llm_adapter.py` (`set_esign_binding`), `ai-landing-engine/site_agent.py` (`check_fixed_value_stated`) | `ai-landing-engine/tests/test_wiring_tools.py`, `ai-landing-engine/tests/eval_wiring.py` (w01-w15) |
| Ligar campos de arquivo aos anexos do CRM | ai-edit-reaches-desmultado-quality | `ai-landing-engine/site_wiring.py` (`set_attachment`) | `ai-landing-engine/tests/test_wiring_tools.py`, `tests/test_esign.py` (163, 171) |
| Botão de envio do documento | ai-edit-reaches-desmultado-quality | `ai-landing-engine/site_wiring.py` (`set_send`), `ai-landing-engine/esign-wire.js`, `ai-landing-engine/esign_button.py` (`_place_wire_script`) | `tests/test_esign.py` (162-164, 171), `ai-landing-engine/tests/test_wiring_tools.py` |
| Verificação antes de responder | ai-edit-reaches-desmultado-quality | `ai-landing-engine/esign_wiring.py` (`verify`), `ai-landing-engine/agent_loop.py` (`_wiring_open`), `ai-landing-engine/site_agent.py` (`_check_esign_wiring`) | `tests/test_agent_loop_edge.py`, `ai-landing-engine/tests/test_agent_loop.py` |
| Marcador de chaves duplas fora do código do dono | ai-edit-reaches-desmultado-quality | `ai-landing-engine/esign_wiring.py`, `ai-landing-engine/site_wiring.py` | `ai-landing-engine/tests/test_wiring_tools.py` |
| O painel mostra o que a página liga | ai-edit-reaches-desmultado-quality | `ai-landing-engine/esign_templates.py` (`wiring`), `edge-host/src/esign_routes.h` (`esign_wiring_route`), `admin-panel/index.html` (`esign-wiring`) | `ai-landing-engine/tests/test_esign_templates.py` (`WiringViewTests`), `tests/test_crm_panel.py` |
| Leitura estruturada de arquivos grandes | ai-edit-reaches-desmultado-quality | `ai-landing-engine/agent_loop.py` (`tool_outline`, `tool_read_lines`) | `ai-landing-engine/tests/test_agent_loop.py`, `ai-landing-engine/tests/test_wiring_tools.py` |
| Orçamento por tarefa composta | ai-edit-reaches-desmultado-quality | `ai-landing-engine/agent_loop.py` (`max_steps`, `max_usd`, `_limit_error`, `_anthropic_cached`) | `ai-landing-engine/tests/test_agent_loop.py` (`PromptCaching`), `ai-landing-engine/tests/test_wiring_tools.py` |
| Cenários de fluxo de documento na avaliação | ai-edit-reaches-desmultado-quality | `ai-landing-engine/tests/eval_wiring.py`, `ai-landing-engine/tests/run_eval.py`, `.github/workflows/ci.yml` | `ai-landing-engine/tests/test_eval_wiring.py`, `tests/test_esign.py` (171) |
| Rota pública de leitura por tipo de documento | ai-edit-reaches-desmultado-quality | `edge-host/src/esign_routes.h` (`esign_page_read`), `ai-landing-engine/document_reader.py` | `tests/test_esign.py` (165-170), `ai-landing-engine/tests/test_document_reader.py` |
| Limites, custo e orçamento | ai-edit-reaches-desmultado-quality | `edge-host/src/esign_routes.h` (`ESIGN_READ_HOURLY`, `esign_reading_json`), `edge-host/migrations/042_esign_reading.sql`, `admin-panel/index.html` (`esign-reading`) | `tests/test_esign.py` (166, 168), `tests/test_crm_panel.py` |
| Privacidade dos documentos lidos | ai-edit-reaches-desmultado-quality | `ai-landing-engine/document_reader.py`, `edge-host/src/crm.h` (erase) | `tests/test_esign.py` (167, 170), `ai-landing-engine/tests/test_document_reader.py` |
| Preenchimento declarativo da página | ai-edit-reaches-desmultado-quality | `ai-landing-engine/esign-wire.js` (`data-esign-read-as`), `ai-landing-engine/esign_wiring.py` | `tests/test_esign.py` (164, 169) |
| Histórico de alterações persistente | site-agent-history-and-progress | `edge-host/src/agent_history.h`, `edge-host/migrations/043_agent_history.sql`, `edge-host/src/routes.h` (`run_site_agent`, `handle_agent_history`, `agent_history_erase`), `edge-host/src/crm.h` (`erase_site`), `admin-panel/index.html` (`agent-history`) | `tests/test_agent_loop_edge.py` (11-13), `tests/test_crm_panel.py` |
| Detalhes de cada item do histórico | site-agent-history-and-progress | `edge-host/src/agent_history.h` (`get`), `admin-panel/index.html` (`toggleAgentDetails`) | `tests/test_agent_loop_edge.py` (11), `tests/test_crm_panel.py` |
| A alteração aplicada tem efeito visível ou o dono é avisado | site-agent-history-and-progress | `ai-landing-engine/effect_check.py`, `ai-landing-engine/agent_loop.py` (`_effect_hold`, `_finish`), `admin-panel/index.html` (`agent-warnings`) | `ai-landing-engine/tests/test_effect_check.py`, `tests/test_agent_loop_edge.py` (14), `tests/test_crm_panel.py` |
| Aplicar bloqueado com barra de progresso | site-agent-history-and-progress | `admin-panel/index.html` (`agentCall`, `agent-progress`) | `tests/test_crm_panel.py` |
