"""Playwright-based LinkedIn publisher supporting session reuse, media/PDF upload, and first comments."""

from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from typing import Any, Optional

from linked_suite.config import Settings
from linked_suite.linkedin.base import (
    BaseLinkedInPublisher,
    LinkedInAuthError,
    LinkedInCheckpointError,
)
from linked_suite.models import AttachMode, PublishResult, ScheduledPostRecord

logger = logging.getLogger(__name__)


def _resolve_attachment_choice(
    post: ScheduledPostRecord, media_preference: str
) -> tuple[list[Path], Optional[Path]]:
    """Decide whether to upload images or a PDF document for a given post.

    LinkedIn's post composer allows either images/video OR a PDF document per post.
    """
    media_files = post.existing_media_files()
    doc_file = post.existing_document_file()
    mode = post.attach_mode

    if mode == AttachMode.TEXT_ONLY:
        return [], None
    if mode == AttachMode.DOCUMENT:
        return ([], doc_file) if doc_file else (media_files, None)
    if mode == AttachMode.IMAGE:
        return (media_files, None) if media_files else ([], doc_file)

    # AUTO mode -> respect global preference
    if media_preference == "document" and doc_file:
        return [], doc_file
    if media_files:
        return media_files, None
    return [], doc_file


class PlaywrightLinkedInPublisher(BaseLinkedInPublisher):
    """Publishes LinkedIn posts via real Chromium browser automation using Playwright."""

    name = "playwright"

    def __init__(self, settings: Settings, headless: Optional[bool] = None) -> None:
        self.settings = settings
        self.headless = settings.linkedin_headless if headless is None else headless
        self.session_path: Path = settings.linkedin_session_path

    def session_status(self) -> dict[str, Any]:
        """Inspect local session file without launching a browser."""
        info: dict[str, Any] = {
            "backend": self.name,
            "session_path": str(self.session_path),
            "session_exists": self.session_path.exists(),
            "has_li_at": False,
            "cookie_count": 0,
            "credentials_configured": bool(self.settings.linkedin_email and self.settings.linkedin_password),
            "linkedin_email": self.settings.linkedin_email,
        }
        if self.session_path.exists():
            try:
                data = json.loads(self.session_path.read_text(encoding="utf-8"))
                cookies = data.get("cookies", []) if isinstance(data, dict) else []
                info["cookie_count"] = len(cookies)
                info["has_li_at"] = any(
                    isinstance(c, dict) and c.get("name") == "li_at" and bool(c.get("value"))
                    for c in cookies
                )
            except Exception:
                pass
        return info

    def save_li_at_cookie(self, raw_cookie_or_json: str) -> Path:
        """Persist a LinkedIn `li_at` cookie value or cookie JSON export into Playwright storage_state."""
        raw = (raw_cookie_or_json or "").strip()
        if not raw:
            raise ValueError("Cookie value cannot be empty.")

        cookies: list[dict[str, Any]] = []
        if raw.startswith("{") or raw.startswith("["):
            parsed = json.loads(raw)
            if isinstance(parsed, dict) and "cookies" in parsed:
                cookies = list(parsed["cookies"])
            elif isinstance(parsed, list):
                for item in parsed:
                    if not isinstance(item, dict) or not item.get("name"):
                        continue
                    same_site = str(item.get("sameSite", "None") or "None").capitalize()
                    if same_site not in {"Strict", "Lax", "None"}:
                        same_site = "None"
                    cookies.append(
                        {
                            "name": str(item["name"]),
                            "value": str(item.get("value", "")),
                            "domain": str(item.get("domain", ".www.linkedin.com")),
                            "path": str(item.get("path", "/")),
                            "httpOnly": bool(item.get("httpOnly", False)),
                            "secure": bool(item.get("secure", True)),
                            "sameSite": same_site,
                        }
                    )
        else:
            # Allow pasting `li_at=AQE...` or just `AQE...`
            val = raw.split("=", 1)[1].strip() if raw.startswith("li_at=") else raw
            val = val.strip().strip('"').strip("'")
            cookies = [
                {
                    "name": "li_at",
                    "value": val,
                    "domain": ".www.linkedin.com",
                    "path": "/",
                    "httpOnly": True,
                    "secure": True,
                    "sameSite": "None",
                }
            ]

        if not cookies:
            raise ValueError("No valid LinkedIn cookies found in input.")

        state = {"cookies": cookies, "origins": []}
        self.session_path.parent.mkdir(parents=True, exist_ok=True)
        self.session_path.write_text(json.dumps(state, indent=2), encoding="utf-8")
        return self.session_path

    def _is_checkpoint_page(self, page) -> bool:
        url = (page.url or "").lower()
        if any(m in url for m in ("/checkpoint/", "/challenge/")):
            return True
        try:
            title = (page.title() or "").lower()
            if any(m in title for m in ("security verification", "captcha", "challenge")):
                return True
            body = (page.locator("body").inner_text(timeout=3000) or "").lower()
            if any(
                m in body
                for m in (
                    "we sent a code to your email",
                    "6-digit verification code",
                    "6 digit code",
                    "verify your identity",
                    "security verification",
                    "enter the code",
                )
            ):
                return True
        except Exception:
            pass
        return False

    def _is_logged_in(self, page) -> bool:
        url = (page.url or "").lower()
        if "/feed" in url and "/login" not in url:
            return True
        try:
            return (
                page.locator(
                    "button:has-text('Start a post'), .share-box-feed-entry__trigger, button:has-text('بدء منشور')"
                ).count()
                > 0
            )
        except Exception:
            return False

    def _ensure_authenticated(
        self,
        page,
        context,
        interactive_wait_seconds: int = 0,
        verification_code_provider=None,
    ) -> None:
        page.goto("https://www.linkedin.com/feed/", wait_until="domcontentloaded", timeout=45000)
        time.sleep(2.5)

        if self._is_logged_in(page):
            return

        if not self.settings.linkedin_email or not self.settings.linkedin_password:
            raise LinkedInAuthError(
                "Missing LINKEDIN_EMAIL or LINKEDIN_PASSWORD and no valid saved session."
            )

        logger.info("Authenticating with LinkedIn as %s...", self.settings.linkedin_email)
        page.goto("https://www.linkedin.com/login", wait_until="domcontentloaded", timeout=45000)
        time.sleep(2.0)

        email_input = (
            page.locator(
                "input#username, input[name='session_key'], input[type='email'], input[autocomplete='username']"
            )
            .locator("visible=true")
            .first
        )
        email_input.wait_for(state="visible", timeout=20000)
        email_input.fill(self.settings.linkedin_email)

        password_input = (
            page.locator(
                "input#password, input[name='session_password'], input[type='password'], input[autocomplete='current-password']"
            )
            .locator("visible=true")
            .first
        )
        password_input.wait_for(state="visible", timeout=20000)
        password_input.fill(self.settings.linkedin_password)

        submit_btn = (
            page.get_by_role("button", name="Sign in", exact=True)
            .or_(page.get_by_role("button", name="تسجيل الدخول", exact=True))
            .or_(page.locator("button[type='submit']"))
            .locator("visible=true")
            .first
        )
        submit_btn.click()
        page.wait_for_load_state("domcontentloaded", timeout=45000)
        time.sleep(5.0)

        if self._is_checkpoint_page(page):
            if verification_code_provider is not None:
                code = (verification_code_provider() or "").strip()
                if code:
                    code_input = (
                        page.locator(
                            "input[name='pin'], input[type='text'], input[type='number'], input[inputmode='numeric']"
                        )
                        .locator("visible=true")
                        .first
                    )
                    code_input.wait_for(state="visible", timeout=15000)
                    code_input.fill(code)
                    verify_btn = (
                        page.get_by_role("button", name="Submit", exact=False)
                        .or_(page.get_by_role("button", name="Verify", exact=False))
                        .or_(page.locator("button[type='submit']"))
                        .locator("visible=true")
                        .first
                    )
                    verify_btn.click()
                    page.wait_for_load_state("domcontentloaded", timeout=45000)
                    time.sleep(5.0)

            if not self._is_logged_in(page) and interactive_wait_seconds > 0 and not self.headless:
                logger.info(
                    "LinkedIn requested interactive verification. Waiting up to %ds for user completion...",
                    interactive_wait_seconds,
                )
                deadline = time.time() + interactive_wait_seconds
                while time.time() < deadline:
                    if self._is_logged_in(page):
                        break
                    time.sleep(2)

            if not self._is_logged_in(page):
                raise LinkedInCheckpointError(
                    "LinkedIn requested email/2FA security verification "
                    f"(URL: {page.url}). Complete verification once via "
                    "`linked-suite linkedin login --headed` (desktop), "
                    "`linked-suite linkedin login --headless` (enter the 6-digit email code), "
                    "or `linked-suite linkedin import-cookie <li_at>` to persist your session to "
                    f"`{self.session_path}`."
                )

        if not self._is_logged_in(page):
            err_locator = page.locator("#error-for-password, #error-for-username, [role='alert']")
            err_text = err_locator.first.inner_text().strip() if err_locator.count() > 0 else ""
            raise LinkedInAuthError(
                f"LinkedIn login did not reach /feed (current URL: {page.url}). {err_text}".strip()
            )

        self.session_path.parent.mkdir(parents=True, exist_ok=True)
        context.storage_state(path=str(self.session_path))
        logger.info("Saved authenticated LinkedIn session to %s", self.session_path)

    def _open_context(self, playwright):
        browser = playwright.chromium.launch(
            headless=self.headless,
            args=["--disable-blink-features=AutomationControlled", "--no-sandbox"],
        )
        kwargs: dict[str, Any] = {
            "viewport": {"width": 1366, "height": 900},
            "locale": "en-US",
        }
        if self.session_path.exists():
            kwargs["storage_state"] = str(self.session_path)
        context = browser.new_context(**kwargs)
        page = context.new_page()
        return browser, context, page

    def verify_session(
        self,
        interactive_wait_seconds: int = 0,
        verification_code_provider=None,
    ) -> tuple[bool, str]:
        """Verify LinkedIn login/session without creating any post."""
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            try:
                browser, context, page = self._open_context(p)
            except Exception as exc:
                return (
                    False,
                    f"Could not launch Chromium via Playwright ({exc}). "
                    "Run `playwright install --with-deps chromium` first.",
                )
            try:
                self._ensure_authenticated(
                    page,
                    context,
                    interactive_wait_seconds=interactive_wait_seconds,
                    verification_code_provider=verification_code_provider,
                )
                return True, f"Authenticated on LinkedIn ({page.url}); session saved to {self.session_path}"
            except LinkedInCheckpointError as exc:
                return False, str(exc)
            except Exception as exc:
                return False, f"LinkedIn verification failed: {exc}"
            finally:
                browser.close()

    def publish(self, post: ScheduledPostRecord) -> PublishResult:
        """Publish a post to LinkedIn via Playwright (text + media/document + optional first comment)."""
        from playwright.sync_api import sync_playwright

        media_files, doc_file = _resolve_attachment_choice(post, self.settings.media_preference)

        with sync_playwright() as p:
            try:
                browser, context, page = self._open_context(p)
            except Exception as exc:
                return PublishResult(
                    success=False,
                    backend=self.name,
                    error=f"Could not launch Chromium ({exc}). Run `playwright install --with-deps chromium`.",
                )

            try:
                self._ensure_authenticated(page, context)

                # 1. Open composer modal ("Start a post")
                start_btn = (
                    page.get_by_role("button", name="Start a post", exact=False)
                    .or_(page.get_by_role("button", name="بدء منشور", exact=False))
                    .or_(page.locator("button.share-box-feed-entry__trigger"))
                    .locator("visible=true")
                    .first
                )
                start_btn.wait_for(state="visible", timeout=20000)
                start_btn.click()
                time.sleep(1.5)

                # 2. Enter post body
                editor = (
                    page.locator("div.ql-editor[contenteditable='true'], div[role='textbox'][contenteditable='true']")
                    .locator("visible=true")
                    .first
                )
                editor.wait_for(state="visible", timeout=15000)
                editor.click()
                editor.fill(post.content)
                time.sleep(1.0)

                # 3. Attach image(s) or PDF document
                if media_files:
                    self._attach_media_files(page, media_files)
                elif doc_file:
                    self._attach_document(page, doc_file, title=post.title or "Document")

                # 4. Click "Post" button
                post_btn = (
                    page.get_by_role("button", name="Post", exact=True)
                    .or_(page.get_by_role("button", name="نشر", exact=True))
                    .or_(page.locator("button.share-actions__primary-action"))
                    .locator("visible=true")
                    .last
                )
                post_btn.wait_for(state="visible", timeout=15000)
                post_btn.click()
                time.sleep(5.0)

                # 5. Capture published post URL from toast ("View post")
                post_url: Optional[str] = None
                view_link = page.locator("a:has-text('View post'), a:has-text('عرض المنشور'), a[href*='/feed/update/']").first
                if view_link.count() > 0:
                    href = view_link.get_attribute("href")
                    if href:
                        post_url = href if href.startswith("http") else f"https://www.linkedin.com{href}"

                # 6. Optionally post first comment (e.g., source/GitHub URL from devtlaks emails)
                comment_ok = False
                if self.settings.auto_first_comment and post.first_comment and post_url:
                    comment_ok = self._post_first_comment(page, post_url, post.first_comment)

                # Refresh saved session cookies
                context.storage_state(path=str(self.session_path))

                return PublishResult(
                    success=True,
                    post_url=post_url,
                    first_comment_posted=comment_ok,
                    backend=self.name,
                    message="Published successfully via Playwright.",
                )
            except Exception as exc:
                logger.exception("Playwright publish failed for post #%d", post.id)
                shot_path: Optional[str] = None
                try:
                    debug_dir = self.settings.data_dir / "debug"
                    debug_dir.mkdir(parents=True, exist_ok=True)
                    dest = debug_dir / f"publish_error_post_{post.id}.png"
                    page.screenshot(path=str(dest), full_page=True)
                    shot_path = str(dest)
                except Exception:
                    pass
                return PublishResult(
                    success=False,
                    backend=self.name,
                    error=str(exc),
                    screenshot_path=shot_path,
                )
            finally:
                browser.close()

    def _attach_media_files(self, page, media_files: list[Path]) -> None:
        """Upload one or more image/video files inside the LinkedIn post composer."""
        file_paths = [str(f.resolve()) for f in media_files[:9]]
        media_btn = page.locator(
            "button[aria-label*='Add media' i], "
            "button[aria-label*='Add a photo' i], "
            "button[aria-label*='إضافة وسائط']"
        ).locator("visible=true").first
        if media_btn.count() > 0:
            with page.expect_file_chooser(timeout=15000) as fc_info:
                media_btn.click()
            fc_info.value.set_files(file_paths)
        else:
            file_input = page.locator("input[type='file'][accept*='image']").first
            file_input.set_input_files(file_paths)

        time.sleep(2.5)
        next_btn = (
            page.get_by_role("button", name="Next", exact=True)
            .or_(page.get_by_role("button", name="Done", exact=True))
            .or_(page.get_by_role("button", name="التالي", exact=True))
            .or_(page.get_by_role("button", name="تم", exact=True))
            .locator("visible=true")
            .last
        )
        if next_btn.count() > 0:
            next_btn.click()
            time.sleep(1.5)

    def _attach_document(self, page, doc_file: Path, title: str) -> None:
        """Upload a PDF carousel/document inside the LinkedIn post composer."""
        more_btn = page.locator("button[aria-label*='More' i], button[aria-label*='المزيد']").locator("visible=true").first
        if more_btn.count() > 0:
            more_btn.click()
            time.sleep(0.8)

        doc_btn = page.locator(
            "button[aria-label*='Add a document' i], button:has-text('Add a document'), button:has-text('إضافة مستند')"
        ).locator("visible=true").first
        doc_btn.wait_for(state="visible", timeout=10000)
        doc_btn.click()
        time.sleep(1.0)

        file_input = page.locator("input[type='file']").first
        file_input.set_input_files(str(doc_file.resolve()))
        time.sleep(2.5)

        title_input = page.locator("input[placeholder*='title' i], input[aria-label*='title' i]").locator("visible=true").first
        if title_input.count() > 0:
            title_input.fill(title[:100])

        done_btn = (
            page.get_by_role("button", name="Done", exact=True)
            .or_(page.get_by_role("button", name="تم", exact=True))
            .locator("visible=true")
            .last
        )
        if done_btn.count() > 0:
            done_btn.click()
            time.sleep(1.5)

    def _post_first_comment(self, page, post_url: str, comment_text: str) -> bool:
        """Navigate to the freshly published post and submit the first comment."""
        try:
            page.goto(post_url, wait_until="domcontentloaded", timeout=30000)
            time.sleep(2.5)
            comment_box = page.locator(
                "div.comments-comment-box__editor div[contenteditable='true'], "
                "div[aria-label*='Add a comment' i], "
                "div[aria-label*='إضافة تعليق']"
            ).locator("visible=true").first
            comment_box.wait_for(state="visible", timeout=15000)
            comment_box.click()
            comment_box.fill(comment_text)
            time.sleep(0.8)
            submit_btn = (
                page.locator("button.comments-comment-box__submit-button")
                .or_(page.get_by_role("button", name="Comment", exact=True))
                .or_(page.get_by_role("button", name="تعليق", exact=True))
                .locator("visible=true")
                .last
            )
            submit_btn.click()
            time.sleep(2.0)
            return True
        except Exception as exc:
            logger.warning("Could not post first comment on %s: %s", post_url, exc)
            return False
