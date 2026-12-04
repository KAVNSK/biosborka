# Проверки

Для локальной разработки тесты и испытательные данные собраны в `archive/local_verification/tests/`. Из корня рабочей копии:

```powershell
$env:PATENTBRIDGE_OCSR_CONFIG = 'work/no-ocsr-test.json'
$env:PYTHONUTF8 = '1'
python -m unittest discover -s archive/local_verification/tests -v
node archive/local_verification/tests/test_ui_navigation.cjs
```

Команда рассчитана на локальную рабочую папку с архивом. Код тестов, тестовые входы и результаты прогонов сознательно не включены в Git. Проверки преследуют разные цели: модульные проверяют контракты, а полные прогоны подтверждают реальные ответы модели и результат экспорта.

- [Проверка наборов организаторов](DEMO_VALIDATION.md)
- [Устройство стресс-проверки](STRESS.md)
