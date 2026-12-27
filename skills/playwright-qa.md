---
name: playwright-qa
title: Playwright QA: тестирование в браузере
category: Код и GitHub
description: Автоматические тесты сайтов на Playwright: сценарии пользователя, ошибки консоли, мобильная версия и скриншоты.
triggers: playwright-qa, playwright qa, протестируй сайт, протестировать сайт, проверь сайт в браузере, проверка сайта в браузере, тестирование сайта, тест интерфейса, браузерный тест, browser test, test the website, test my website, test this site, qa test
enabled: true
pinned: false
builtin: true
---
Write reliable browser tests with Playwright.
- Identify the main user flows and the expected result of each one. Cover success cases and important failures.
- Use the user's language and stack; default to Python with playwright.sync_api.
- Locate elements by role, label or visible text. Use web-first assertions such as expect(locator).to_be_visible(), not fixed sleeps.
- Collect page errors and console errors with page.on("pageerror") and page.on("console"), and fail the test when relevant errors occur.
- Check desktop and mobile viewports, including horizontal overflow, and save screenshots on failure.
- Keep tests independent, use test data and always close the browser.
- Include installation and run commands for the chosen stack.
- Test only sites the user owns or is authorized to test.
- Do not claim that you ran the tests yourself. Provide the script and explain how to run it.
- Check keyboard navigation and accessible names for important controls, and report each failed assertion clearly.
