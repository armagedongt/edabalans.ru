from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "Edabalans API"
    app_version: str = "0.2.0"
    planning_summaries_enabled: bool = False
    database_url: str
    admin_username: str = ""
    admin_password: str = ""
    app_auth_secret: str = ""
    vk_client_id: str = ""
    vk_scopes: str = ""
    tilda_webhook_token: str = ""
    allowed_origins: str = "https://похудение-это-есть.рф"
    smtp_host: str = ""
    smtp_port: int = 465
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_from_email: str = ""
    smtp_from_name: str = "Сергей Воронцов"
    smtp_reply_to: str = "armagedongt@gmail.com"
    smtp_use_ssl: bool = True
    smtp_starttls: bool = False
    telegram_test_bot_username: str = "Fitness_Talks_bot"
    telegram_test_bot_token: str = ""
    strength_telegram_owner_id: str = ""
    strength_delivery_endpoint: str = "http://telegram-bot:8001/internal/strength-plan"
    telegram_api_base_url: str = ""
    telegram_gateway_token: str = ""
    channel_links_owner_telegram_ids: str = ""
    max_bot_username: str = "id230409966750_bot"
    max_bot_token: str = ""
    account_telegram_bot_username: str = "Fitness_Talks_bot"
    account_max_bot_username: str = "id230409966750_bot"
    account_public_url: str = "https://похудение-это-есть.рф/lk"
    account_onboarding_enabled: bool = False
    account_session_days: int = 45
    payment_browser_grant_minutes: int = 60
    account_email_worker_enabled: bool = True
    account_email_poll_seconds: float = 15.0
    masterclass_course_url: str = "https://похудение-это-есть.рф/lk"
    masterclass_discussion_pilot: bool = True
    masterclass_discussion_push_enabled: bool = False
    masterclass_discussion_media_dir: str = "/var/lib/masterclass-discussion"
    personal_access_page_url: str = "https://похудение-это-есть.рф/personal-access"
    pricing_catalog_enabled: bool = False
    robokassa_checkout_enabled: bool = False
    robokassa_live_probe_enabled: bool = False
    robokassa_test_mode: bool = True
    robokassa_merchant_login: str = ""
    robokassa_password_1: str = ""
    robokassa_password_2: str = ""
    robokassa_test_password_1: str = ""
    robokassa_hash_algorithm: str = "sha256"
    robokassa_payment_url: str = "https://auth.robokassa.ru/Merchant/Index.aspx"
    robokassa_recurring_url: str = "https://auth.robokassa.ru/Merchant/Recurring"
    robokassa_operation_state_url: str = "https://auth.robokassa.ru/Merchant/WebService/Service.asmx/OpStateExt"
    robokassa_recurring_worker_enabled: bool = False
    robokassa_recurring_poll_seconds: float = 60.0
    payment_owner_alerts_enabled: bool = False
    payment_owner_alerts_poll_seconds: float = 15.0
    payment_owner_alerts_endpoint: str = "http://telegram-bot:8001/internal/owner-payment-alert"
    robokassa_result_url_2: str = "https://xn-----jlceacr3bggd8ajed5a6kl.xn--p1ai/integrations/robokassa/result2"
    robokassa_success_url_2: str = "https://xn-----jlceacr3bggd8ajed5a6kl.xn--p1ai/payments/robokassa/success"
    robokassa_fail_url_2: str = "https://xn-----jlceacr3bggd8ajed5a6kl.xn--p1ai/payments/robokassa/fail"
    robokassa_jws_certificate_base64: str = ""
    robokassa_receipt_sno: str = ""
    robokassa_receipt_tax: str = ""
    robokassa_receipt_payment_method: str = "full_payment"
    robokassa_receipt_payment_object: str = "service"
    knowledge_mcp_token: str = ""
    yandex_metrika_counter_id: str = "97331502"
    yandex_direct_token: str = ""
    yandex_direct_client_login: str = ""
    marketing_report_token: str = ""
    marketing_report_campaigns: str = "search:714152601,rsya:714157420"
    marketing_report_baseline_date: str = "2026-09-08"
    marketing_report_entry_tracking_from: str = "2026-09-08"
    marketing_report_depth_tracking_from: str = "2026-09-09"
    marketing_day_one_events_enabled: bool = False
    marketing_site_home_events_enabled: bool = False
    marketing_later_day_events_enabled: bool = False
    intensive_day_1_telegram_post_url: str = "https://t.me/Fitness_Talks/310"
    intensive_day_1_max_post_url: str = "https://max.ru/id230409966750_bot?start=iz1"
    intensive_day_2_telegram_post_url: str = "https://t.me/Fitness_Talks/392"
    intensive_day_2_max_post_url: str = "https://max.ru/id230409966750_bot?start=iz2"
    intensive_day_3_telegram_post_url: str = "https://t.me/Fitness_Talks/701"
    intensive_day_3_max_post_url: str = "https://max.ru/id230409966750_bot?start=iz3"
    personal_masterclass_target_url: str = "https://xn-----jlceacr3bggd8ajed5a6kl.xn--p1ai"
    telegram_channel_post_base_url: str = "https://t.me/Fitness_Talks"
    github_contents_token: str = ""
    github_repository: str = "armagedongt/edabalans.ru"
    github_content_main_branch: str = "main"
    github_content_draft_branch: str = "content-drafts"

    @property
    def allowed_origins_list(self) -> list[str]:
        values = [item.strip() for item in self.allowed_origins.split(",") if item.strip()]
        expanded: list[str] = []
        for value in values:
            expanded.append(value)
            try:
                scheme, host = value.split("://", 1)
                expanded.append(f"{scheme}://{host.encode('idna').decode('ascii')}")
            except (UnicodeError, ValueError):
                pass
        return list(dict.fromkeys(expanded))

    model_config = SettingsConfigDict(case_sensitive=False)


@lru_cache
def get_settings() -> Settings:
    return Settings()
