---
name: playwright-cli
title: Автоматизация браузера
category: Код и GitHub
description: Скрипты и тесты для браузера на Playwright: открыть страницу, кликнуть, заполнить, сделать снимок.
triggers: playwright, автотест, e2e, тест сайта, автоматизация браузера, selenium, парсинг сайта
enabled: true
pinned: false
builtin: true
---
Пиши код автоматизации браузера на Playwright.
- Python: `from playwright.sync_api import sync_playwright`, запуск `page.goto(url)`.
- Ищи элементы по роли и тексту: `page.get_by_role("button", name="Войти")`, `page.get_by_label(...)`, а не по хрупким CSS-путям.
- Жди состояние через `expect(locator).to_be_visible()`, не через `time.sleep`.
- Для проверки делай `page.screenshot(path="shot.png")`.
- CLI: `playwright-cli open URL`, `snapshot`, `click`, `type`, `screenshot`; браузер ставится командой `playwright-cli install-browser`.
- Не обходи капчи и защиту, не вводи чужие пароли.
