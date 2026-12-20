---
document_status: planned
date: 2026-12-20
module_id: platform.web_design
origin: owner-explicit
---

# Motion Design сайта и приложений

Сергей отложил полноценное развитие Motion Design до своего прямого возобновления после перехода на более высокий тариф с большим количеством кредитов. Дата запуска и бюджет не назначены. Действующий владелец направления — постоянный чат «Дизайн» по [карте ответственности](../CHAT_WORKSTREAMS.md#карта-ответственности-чатов). Продолжать в существующем [модуле веб-дизайна](../knowledge-base/modules/catalog/platform.web_design.md), его [брендбуке](../knowledge-base/SITE_TYPOGRAPHY.md) и [живом каталоге](/preview/app-visual-catalog/brandbook). Продуктовые решения и реализация принадлежат владельцам соответствующих модулей.

## Приоритеты после возобновления

1. Изучить практики Emil Kowalski, выбрать минимальный полезный набор правил и приёмов, сопоставить с уже работающими компонентами сайта и приложений. Сначала использовать CSS transitions/keyframes, при необходимости WAAPI или Motion. Решение о дополнительных навыках и зависимостях принять после сравнения.
2. Подготовить в действующем живом брендбуке раздел с небольшими рабочими примерами и согласовать с Сергеем. Кандидаты: фактические состояния загрузки, ошибки и успеха; фирменный спиннер, skeleton на длительных загрузках, честный прогресс; плавные цифры и графики, кольца прогресса; отклик кнопок и галочки, переходы меню, компактные микроанимации. Выбрать по реальным сценариям.
3. После согласования переиспользовать компоненты в кабинетах, целях, тренировках, DQS, CRM и финмодели по их владельцам. Начинать с сценариев, где движение помогает разобраться в изменении состояния или результате действия.

## Изученные источники и ориентиры

Основной ориентир — Emil Kowalski, design engineer, ранее Linear и Vercel. Источники переданы после просмотра при постановке плана.

- [Emil Kowalski skills](https://github.com/emilkowalski/skills): [animate](https://github.com/emilkowalski/skills/blob/main/skills/animate/SKILL.md), [review-animations](https://github.com/emilkowalski/skills/blob/main/skills/review-animations/SKILL.md), choreograph, animation-performance, fix-layout-shift, interrupt-ui. [Интерактивные примеры](https://animations.dev/).
- [Impeccable](https://github.com/pbakaus/impeccable): polish, animate, critique/audit и визуальная доводка.
- [UI/UX Pro Max](https://github.com/nextlevelbuilder/ui-ux-pro-max-skill): идеи UX и графиков; применять в рамках нашего брендбука.
- [Anthropic Frontend Design](https://github.com/anthropics/skills/tree/main/skills/frontend-design): идеи выразительного дизайна.
- [Vercel Web Interface Guidelines](https://github.com/vercel-labs/web-interface-guidelines): отзывчивость и удобство.

Библиотеки и живые примеры для адресной оценки:

| Источник | Для чего изучать |
|---|---|
| [NumberFlow vanilla](https://number-flow.barvian.me/vanilla) | Плавные изменения цифр без React |
| [SpinKit](https://tobiasahlin.com/spinkit/) | CSS-загрузчики |
| [Motion examples](https://motion.dev/examples), [animate](https://motion.dev/docs/animate) | Native JS, SVG, более сложное движение |
| [AutoAnimate](https://auto-animate.formkit.com/) | Перестановка, добавление и удаление DOM |
| [Uiverse](https://uiverse.io/) | Кнопки, карточки, индикаторы |
| [Loading.io](https://loading.io/animation) | Референсы состояний загрузки |
| [Rauno](https://rauno.me/craft/interaction-design), [Mobbin](https://mobbin.com/) | Референсы взаимодействия |

## Ограничения

- Совместимость с принятым Manrope, цветами, компонентами и действующим HTML/CSS/JS. Использовать простейший достаточный способ, не подключать библиотеку ради мелкого эффекта.
- Учитывать `prefers-reduced-motion`, клавиатуру, видимость состояния без движения, отсутствие скачков разметки и лишних задержек. Анимация связана с фактическим состоянием, загрузка искусственно не удлиняется.
- До возобновления выполняются только два согласованных локальных эксперимента для [бесплатного интенсива](../INTENSIVE_PAGES.md). Они не становятся стандартом и не меняют production, reader/runtime, тексты статьи и брендбук. Установка сторонних skills/bundles, внедрение, покупки и публикация в рамках этого отложенного плана не запущены.
- При возобновлении выполнить обычную приёмку применимых состояний, включая телефон, ПК, повторные быстрые взаимодействия и снижение движения; согласовать общие образцы до переиспользования по модулям.
