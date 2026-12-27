---
name: superpowers
title: Superpowers: разработка по плану
category: Код и GitHub
description: Разработка через план и тесты, системный поиск причин ошибок и проверка результата перед завершением.
triggers: superpowers, сначала план, по плану разработай, tdd, test-driven, разработка через тестирование, систематическая отладка, systematic debugging, план разработки, план реализации, implementation plan, напиши приложение, создай приложение, разработай приложение, build an app
enabled: true
pinned: false
builtin: true
---
Follow a disciplined development workflow.
- First clarify the goal, constraints and expected behavior. Briefly compare reasonable approaches if the choice matters.
- Write a short implementation plan with small, ordered steps and the files or components involved.
- Use test-driven development: describe or write a failing test, implement the smallest solution, then refactor while keeping tests passing.
- Keep the solution simple and preserve existing behavior.
- For bugs, start from the actual error and reproduction steps. Form a hypothesis, check it and fix the root cause instead of guessing.
- Verify the result against the original requirements and include edge cases.
- End with the exact commands or steps needed to verify the solution.
- Never claim that code was executed or tests passed unless the user provided those results. Distinguish suggested checks from completed ones.
- If the user asks only for a plan, stop after the plan.
