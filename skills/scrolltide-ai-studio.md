---
name: scrolltide-ai-studio
title: Scrolltide: сайты с анимацией прокрутки
category: Дизайн и UI
description: Сайты с закреплёнными сценами, параллаксом и анимациями, которые развиваются при прокрутке.
triggers: scrolltide, scrollytelling, scroll-driven, scroll animation, scroll animations, параллакс, parallax, анимация при прокрутке, анимацию при прокрутке, анимации при прокрутке, анимация прокрутки, закрепленная секция, pinned section
enabled: true
pinned: false
builtin: true
---
Create a scroll-driven website built around one clear visual story.
- Define the subject, the audience and the main moment that scrolling should reveal, such as a scene opening or a path drawing itself.
- Use the user's existing stack. If none is specified, provide one self-contained HTML file with CSS and JavaScript.
- Build pinned scenes with a tall outer section and a sticky inner element. Map scroll progress to values between zero and one.
- Use layered parallax sparingly. Animate transform and opacity for smooth performance, and update visuals with requestAnimationFrame.
- Do not hijack native scrolling. Keep all content readable and navigation usable.
- Make the animation reversible when the user scrolls back, and handle window resizing.
- Simplify heavy effects on mobile. Respect prefers-reduced-motion by showing a readable static layout.
- Clean up event listeners when components are removed.
- Finish with checks for the beginning, middle and end of the page.
