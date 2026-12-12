# Установка

Windows x64, Python 3.11+, .NET 6 Desktop Runtime и SDK с поддержкой net6.0-windows. OWEN Logic 3.3.379.0 должен находиться в `C:\Program Files\Owen\Owen Logic`. Для проверки импорта ST нужен PowerShell 7.

В PowerShell из корня репозитория выполните

```powershell
python -m pip install pymodbus==3.16.3 pyserial==3.5
dotnet build mcp/plus/checks/owen_fbd -o mcp/plus/native
dotnet build mcp/plus/pr103_dll
dotnet build mcp/plus/pr103_native
```

Укажите абсолютные пути в [конфигурации Codex](config/codex-config.example.toml) и перезапустите клиент.

Для ПР103 используйте `owen_logic_pr103_native_build`, `owen_logic_pr103_native_sim` и `owen_logic_pr103_compare`. Запускайте только доверенные проекты. Оригинал сохраняется. Восстановление ссылок включается параметром `restore_references=true`. Перед стендовыми испытаниями проверьте изменения в `references.json`.

Штатный модуль запускает компоненты редактора на отдельном рабочем столе. В своём процессе он отключает поиск устройств и проверку обновлений через Harmony. Установленные DLL не изменяются.

[Документация исходного проекта](README_UPSTREAM.md). В расширениях использован Table2FBD из [Risele/OWL-table](https://github.com/Risele/OWL-table) по [0BSD](mcp/plus/LICENSE). Эта лицензия относится только к заимствованному коду Table2FBD.
