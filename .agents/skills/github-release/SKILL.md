---
name: github-release
description: >-
  Регламент автоматической сборки, версионирования и публикации релизов AIDA на GitHub.
  Используйте этот навык, когда нужно "создать релиз", "выпустить новую версию", "обновить тег",
  "сформировать changelog" или запустить scripts/create_release.
---

# GitHub Release Skill - СКРИПТ ВЫПУСКА ВЕРСИЙ

## Как использовать

### Базовая версия (`deploy/create_release.ps1`)

Простой скрипт для создания релиза:

```powershell
.\deploy\create_release.ps1 -Version "4.56.0"
```

Или с кастомными параметрами:

```powershell
.\deploy\create_release.ps1 -Version "4.56.0" -ReleaseTitle "Release v4.56.0" -CommitMessage "release: v4.56.0 - description"
```

---

## Что делает скрипт

1. **Regression Quality Gate** - автоматический прогон траекторных эвалов и проверка прохождения порога качества (>=95%). Блокирует релиз при регрессиях.
2. **Проверка версии** - автоматически добавляет префикс `v` если нужно
3. **Обновление README.md** - обновляет версию в badge
4. **Обновление CHANGELOG.md** - добавляет новую версию с датой
5. **Git commit** - коммитит все изменения
6. **Git tag** - создает аннотированный тег
7. **Git push** - пушит на GitHub с тегами
8. **GitHub Release** - создает релиз через gh CLI
