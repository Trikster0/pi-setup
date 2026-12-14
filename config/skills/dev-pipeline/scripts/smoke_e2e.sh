#!/usr/bin/env bash
# End-to-end smoke of the declarative use-case pipeline on a throwaway project.
# Usage: bash smoke_e2e.sh   (needs python3 + pytest; prints PASS/FAIL, exit 1 on any FAIL)
set -u
S="$(cd "$(dirname "$0")" && pwd)"
CORE="$S/../../../extensions/dev-pipeline/core.ts"
P=$(mktemp -d /tmp/spec-e2e.XXXXXX)
LEDGER="$P/.pi/gates.jsonl"
STATE="$P/.pi/pipeline-state.json"
PASS=0; FAIL=0
ok()   { PASS=$((PASS+1)); printf '  \033[32mPASS\033[0m %s\n' "$1"; }
bad()  { FAIL=$((FAIL+1)); printf '  \033[31mFAIL\033[0m %s\n' "$1"; }
step() { printf '\n\033[1m== %s\033[0m\n' "$1"; }
expect_exit() { # expect_exit <want> <label> <cmd...>
  local want=$1 label=$2; shift 2
  "$@" >"$P/e2e.out" 2>&1; local got=$?
  if [ "$got" = "$want" ]; then ok "$label (exit $got)"; else bad "$label: ждали exit $want, получили $got"; sed 's/^/      /' "$P/e2e.out" | head -8; fi
}
expect_contains() { # expect_contains <text> <label>
  case "$1" in *"$2"*) ok "$3";; *) bad "$3: нет «$2» в «$1»";; esac
}

# The state machine, exactly the functions the extension calls.
node_op() { # node_op <op> [arg]
  node --experimental-strip-types -e "
import { loadState, saveState, applyApproval, applyAdvance, decideDispatch, checkSpecArtifacts, initState } from '$CORE';
const path = '$STATE';
const op = process.argv[1], arg = process.argv[2];
const apply = (r) => { if (r.ok) saveState(path, r.state); return r.ok ? 'ok stage=' + r.state.stage : 'REFUSED: ' + r.reason; };
const st = loadState(path);
if (op === 'init') console.log(apply(initState(path, arg, process.argv[3], process.argv[4] || undefined)));
else if (op === 'legacy-fixture') { delete st.track; saveState(path, st); console.log('legacy fixture'); }
else if (op === 'plan') console.log(apply(applyApproval(st, 'plan', true)));
else if (op === 'plan_and_spec') console.log(apply(applyApproval(st, 'plan_and_spec', true)));
else if (op === 'advance') console.log(apply(applyAdvance(st, arg === 'red' ? 1 : 0)));
else if (op === 'show') console.log(st ? st.stage : 'no state');
else if (op === 'guard') console.log(JSON.stringify(decideDispatch(st, 'subagent', { agent: arg })));
else if (op === 'artifacts') console.log(JSON.stringify(checkSpecArtifacts('$P', arg)));
" "$1" "${2:-}" "${3:-}" "${4:-}" 2>&1 | tail -1
}

cd "$P"
mkdir -p .pi src tests spec/changes/add-discounts
printf 'def total_with_discount(amount: int, percent: int) -> int:\n    return amount\n' > src/pricing.py

step "1. init задачи: full, схема version 2"
expect_contains "$(node_op init add-discounts full)" "REFUSED" "новой задаче требуется track"
expect_contains "$(node_op init add-discounts full engineering)" "stage=requirements" "init → requirements"
grep -q '"version": 2' "$STATE" && ok "version 2 в файле состояния" || bad "version не 2"
grep -q '"slices"' "$STATE" && bad "поле slices осталось" || ok "поля slices нет"
node_op legacy-fixture >/dev/null

step "2. до спеки pipeline_check называет недостающие артефакты"
expect_contains "$(node_op artifacts add-discounts)" "intent.md" "назван intent.md"
expect_contains "$(node_op artifacts add-discounts)" "<capability>.md" "названа дельта"

step "3. architect пишет intent.md и дельту"
cat > spec/changes/add-discounts/intent.md <<'EOF'
# add-discounts

## Зачем
Менеджеры считают скидку руками, за один заказ выходят разные суммы.

## Решение
Одна функция расчёта скидки в `src/pricing.py`; скидка применяется к сумме до налога.

## Отвергнутые варианты
Хранить скидку в заказе — два источника истины.

## Границы
Retained: расчёт налога. Modified: расчёт итога. Explicitly unchanged: форматирование счёта.

## Открытые вопросы
Нет.
EOF
cat > spec/changes/add-discounts/pricing.md <<'EOF'
# pricing (delta)

## ADDED UC-1 Скидка на заказ
- **Критичность**: critical
- **Актор**: менеджер
- **Цель**: получить итог заказа с учётом скидки
- **Гарантия успеха**: итог равен сумме минус процент скидки, посчитанный до налога
- **Минимальная гарантия**: скидка вне диапазона 0–100 отклоняется, сумма не меняется
### Сценарии
- UC-1.S1 скидка 10% при сумме 100 → итог 90
- UC-1.S2 скидка 150% → ошибка ValueError, сумма остаётся 100
EOF
cat > spec/changes/add-discounts/decisions.md <<'EOF'
# Решения по add-discounts

## D-1 Округление скидки
- **Вопрос**: округлять ли итог до копеек или считать точно?
- **Ответ**: считать точно, округление только при печати.
- **Почему**: округление на каждом шаге накапливает копейки в больших заказах.
- **Кто и когда**: пользователь, 2026-01-01
- **Влияет на**: UC-1.S1
EOF
cat > spec/rules.md <<'EOF'
# Правила проекта

## R-1 Ошибки расчёта
- **Требование**: скидка вне диапазона 0–100 поднимает ValueError, сумма не меняется.
- **Проверка**: тест `r1_discount_range`
- **Источник**: change `add-discounts`
EOF
out=$(node_op artifacts add-discounts); [ "$out" = "[]" ] && ok "артефакты спеки на месте" || bad "недостаёт: $out"

step "4. согласование плана и спеки: структурная проверка зелёная ДО появления тестов"
expect_exit 0 "spec_check --mode full (структура)" python3 "$S/spec_check.py" --change add-discounts --root "$P" --mode full
expect_exit 1 "spec_check --require-traceability ещё красный (тестов нет)" python3 "$S/spec_check.py" --change add-discounts --root "$P" --mode full --require-traceability
expect_exit 0 "--effective печатает будущую спеку" bash -c "python3 '$S/spec_check.py' --change add-discounts --root '$P' --mode full --effective | grep -q 'UC-1 Скидка'"
cp spec/rules.md "$P/smoke-rules.bak"
sed '/\*\*Проверка\*\*/d' "$P/smoke-rules.bak" > spec/rules.md
expect_exit 1 "правило без «Проверка» → красный" python3 "$S/spec_check.py" --change add-discounts --root "$P" --mode full
cp "$P/smoke-rules.bak" spec/rules.md
mv spec/changes/add-discounts/decisions.md "$P/smoke-decisions.md"
expect_exit 1 "нет decisions.md в full → красный" python3 "$S/spec_check.py" --change add-discounts --root "$P" --mode full
mv "$P/smoke-decisions.md" spec/changes/add-discounts/decisions.md

step "5. стадии: гейты и одобрения работают по отдельности"
expect_contains "$(node_op advance)" "stage=architecture" "requirements → architecture свободно"
expect_contains "$(node_op advance)" "REFUSED" "architecture → implementation без согласования запрещён"
expect_contains "$(node_op guard worker)" '"block":true' "guard блокирует worker до approvals"
expect_contains "$(node_op guard review-tests)" '"block":false' "guard пропускает review-tests"
expect_contains "$(node_op plan_and_spec)" "stage=architecture" "план и спека подтверждены вместе"
expect_contains "$(node_op advance)" "stage=implementation" "architecture → implementation с plan+spec"
expect_contains "$(node_op advance)" "stage=verification" "implementation → verification"

step "6. красный гейт не пускает в done"
expect_exit 1 "check_gates на пустом ledger красный" python3 "$S/check_gates.py" --mode standard --task add-discounts "$LEDGER"
expect_contains "$(node_op advance red)" "REFUSED" "advance(1) → отказ"
expect_contains "$(node_op show)" "verification" "стадия осталась verification"

step "7. TDD: тесты qa падают по поведению (не по импорту) — RED"
cat > tests/test_uc1s1.py <<'EOF'
import pytest

from src.pricing import total_with_discount


def test_uc1s1_discount_reduces_total():
    assert total_with_discount(100, 10) == 90


def test_uc1s2_out_of_range_rejected():
    with pytest.raises(ValueError):
        total_with_discount(100, 150)
EOF
expect_exit 1 "pytest RED: скидка не применяется" bash -c "cd '$P' && python3 -m pytest -q >/dev/null 2>&1; exit \$?"
python3 "$S/run_gate.py" --task add-discounts --slice 1 --gate tests --actor qa --ledger "$LEDGER" --failed 1 --note "RED: UC-1.S1" -- bash -c "cd '$P' && python3 -m pytest -q" >/dev/null 2>&1
ok "красный прогон записан в ledger"

step "8. worker реализует → GREEN + гейты"
cat > src/pricing.py <<'EOF'
def total_with_discount(amount: int, percent: int) -> int:
    if not 0 <= percent <= 100:
        raise ValueError(f"скидка вне диапазона 0–100: {percent}")
    return amount - amount * percent // 100
EOF
python3 "$S/run_gate.py" --task add-discounts --slice 1 --gate tests --actor worker --ledger "$LEDGER" --passed 2 --failed 0 -- bash -c "cd '$P' && python3 -m pytest -q" >/dev/null 2>&1
python3 "$S/run_gate.py" --task add-discounts --slice 0 --gate scope --actor worker --ledger "$LEDGER" --note "applicable: tests, coverage" -- "true" >/dev/null 2>&1
python3 "$S/run_gate.py" --task add-discounts --slice 1 --gate coverage --actor worker --ledger "$LEDGER" --coverage 96.0 -- "true" >/dev/null 2>&1
python3 "$S/run_gate.py" --task add-discounts --slice 1 --gate tests --actor lead --ledger "$LEDGER" --passed 2 --failed 0 -- bash -c "cd '$P' && python3 -m pytest -q" >/dev/null 2>&1
expect_exit 0 "check_gates зелёный" python3 "$S/check_gates.py" --mode standard --task add-discounts "$LEDGER"

step "9. контракт ревью: объяснение и доказательство обязательны"
mkdir -p .pi/reviews
cat > .pi/reviews/lazy.json <<'EOF'
{"reviewer":"review-tests","base_commit":"0000000000000000000000000000000000000000","diff_sha256":"0000000000000000000000000000000000000000000000000000000000000000",
 "summary_for_user":"","findings":[{"severity":"critical","file":"src/pricing.py:1","issue":"деление нацело"}],
 "unverified":[],"verdict":"request_changes"}
EOF
REVIEW_JS="import { reviewReportIssues } from '$CORE';
const r = reviewReportIssues('$P/.pi/reviews').filter(x => x.issues.length);
console.log(JSON.stringify(r));
process.exit(r.length ? 1 : 0);"
expect_exit 1 "отчёт без объяснения и доказательства отвергнут" bash -c "node --experimental-strip-types -e \"$REVIEW_JS\""

step "10. ревьюер находит реальную проблему и доказывает её"
rm -f .pi/reviews/lazy.json
echo "  факт: 15% от 99 = 84.15, а функция даёт $(python3 -c "import sys; sys.path.insert(0,'$P'); from src.pricing import total_with_discount; print(total_with_discount(99,15))")"
EVIDENCE_OUT=$(python3 -c "import sys; sys.path.insert(0,'$P'); from src.pricing import total_with_discount; print(total_with_discount(99,15))")
cat > .pi/reviews/full.json <<EOF
{"reviewer":"review-tests","base_commit":"0000000000000000000000000000000000000000","diff_sha256":"0000000000000000000000000000000000000000000000000000000000000000",
 "summary_for_user":"Скидка считается целочисленно: при сумме, не кратной 100, итог выше точного значения на дробную часть. Найден сценарий, которого нет в спеке.",
 "findings":[{"severity":"major","file":"src/pricing.py:4","issue":"amount * percent // 100 отбрасывает копейки — скидка применяется меньше заявленной",
   "what_happens":"При сумме 99 и скидке 15% итог равен $EVIDENCE_OUT, а точное значение 84.15. Отбрасывание происходит на каждом заказе с некруглой суммой.",
   "impact":"Клиент платит больше, чем обещает процент скидки; разница тихая, ошибки нет, заметна только при сверке вручную.",
   "evidence":[{"cmd":"python3 -c 'from src.pricing import total_with_discount; print(total_with_discount(99, 15))'","output":"$EVIDENCE_OUT"}],
   "suggestion":"Считать в Decimal и округлять явно к меньшему, затем добавить сценарий UC-1.S3 с суммой 99 и скидкой 15%."}],
 "unverified":[],"verdict":"request_changes"}
EOF
expect_exit 0 "полный отчёт с доказательством принят" bash -c "node --experimental-strip-types -e \"$REVIEW_JS\""

step "11. правка спеки: MODIFIED UC-1 + новый сценарий, traceability кусается"
cat > spec/changes/add-discounts/pricing.md <<'EOF'
# pricing (delta)

## ADDED UC-1 Скидка на заказ
- **Критичность**: critical
- **Актор**: менеджер
- **Цель**: получить итог заказа с учётом скидки
- **Гарантия успеха**: итог равен сумме минус процент скидки, округлённый к меньшему
- **Минимальная гарантия**: скидка вне диапазона 0–100 отклоняется, сумма не меняется
### Сценарии
- UC-1.S1 скидка 10% при сумме 100 → итог 90
- UC-1.S2 скидка 150% → ошибка ValueError, сумма остаётся 100
- UC-1.S3 скидка 15% при сумме 99 → итог 84 (округление к меньшему)
EOF
expect_exit 1 "новый сценарий без теста → traceability красный" python3 "$S/spec_check.py" --change add-discounts --root "$P" --require-traceability
cat >> tests/test_uc1s1.py <<'EOF'


def test_uc1s3_discount_rounds_down():
    assert total_with_discount(99, 15) == 84
EOF
expect_exit 1 "тест есть, реализация старая → RED" bash -c "cd '$P' && python3 -m pytest -q >/dev/null 2>&1; exit \$?"
cat > src/pricing.py <<'EOF'
from decimal import Decimal, ROUND_FLOOR


def total_with_discount(amount: int, percent: int) -> int:
    if not 0 <= percent <= 100:
        raise ValueError(f"скидка вне диапазона 0–100: {percent}")
    exact = Decimal(amount) - Decimal(amount) * Decimal(percent) / 100
    return int(exact.to_integral_value(rounding=ROUND_FLOOR))
EOF
python3 "$S/run_gate.py" --task add-discounts --slice 1 --gate tests --actor worker --ledger "$LEDGER" --passed 3 --failed 0 -- bash -c "cd '$P' && python3 -m pytest -q" >/dev/null 2>&1
python3 "$S/run_gate.py" --task add-discounts --slice 1 --gate coverage --actor worker --ledger "$LEDGER" --coverage 97.0 -- "true" >/dev/null 2>&1
python3 "$S/run_gate.py" --task add-discounts --slice 1 --gate tests --actor lead --ledger "$LEDGER" --passed 3 --failed 0 -- bash -c "cd '$P' && python3 -m pytest -q" >/dev/null 2>&1
expect_exit 0 "spec_check --require-traceability зелёный" python3 "$S/spec_check.py" --change add-discounts --root "$P" --mode full --require-traceability
expect_exit 0 "check_gates зелёный после правки" python3 "$S/check_gates.py" --mode standard --task add-discounts "$LEDGER"

step "12. verification → done"
expect_contains "$(node_op advance)" "stage=done" "стадия done"

step "13. приёмка: merge и запрет повторного merge"
expect_exit 0 "spec_merge применил дельту" python3 "$S/spec_merge.py" --change add-discounts --root "$P"
egrep -q '## D-1 Округление скидки' spec/decisions.md && ok "журнал решений дописан" || bad "журнал решений пуст"
egrep -q 'change `add-discounts`' spec/decisions.md && ok "у записи есть Источник" || bad "нет Источник"
grep -q "UC-1.S3" spec/pricing.md && ok "UC-1.S3 влит в spec/pricing.md" || bad "UC-1.S3 не влит"
expect_exit 1 "повторный merge отвергнут" python3 "$S/spec_merge.py" --change add-discounts --root "$P"
expect_exit 1 "старая дельта против новой спеки — ADDED уже существует" python3 "$S/spec_check.py" --change add-discounts --root "$P" --mode full

step "14. Exploration: риск quick не отменяет подтверждение плана"
STATE="$P/.pi/exploration-state.json"
expect_contains "$(node_op init experiment quick exploration)" "stage=requirements" "exploration инициализирован"
expect_contains "$(node_op advance)" "stage=architecture" "переход к плану"
expect_contains "$(node_op guard worker)" '"block":true' "до plan запуск worker запрещён"
expect_contains "$(node_op advance)" "REFUSED" "без plan переход запрещён"
expect_contains "$(node_op plan)" "stage=architecture" "цель и границы подтверждены"
expect_contains "$(node_op advance)" "stage=implementation" "полная спека не требуется"
expect_contains "$(node_op guard worker)" '"block":false' "worker разрешён после plan"

step "15. Новая политика обязательных гейтов"
python3 "$S/run_gate.py" --task experiment --slice 0 --gate scope --actor lead --ledger "$LEDGER" --note "applicable: tests, coverage" -- true >/dev/null 2>&1
python3 "$S/run_gate.py" --task experiment --slice 1 --gate tests --actor lead --ledger "$LEDGER" -- false >/dev/null 2>&1
expect_exit 1 "quick блокирует красные tests" python3 "$S/check_gates.py" --mode quick --task experiment "$LEDGER"
python3 "$S/run_gate.py" --task experiment --slice 1 --gate tests --actor lead --ledger "$LEDGER" -- true >/dev/null 2>&1
python3 "$S/run_gate.py" --task experiment --slice 1 --gate coverage --actor lead --ledger "$LEDGER" -- false >/dev/null 2>&1
expect_exit 0 "full без mutation, даже красный coverage не блокирует" python3 "$S/check_gates.py" --mode full --task experiment "$LEDGER"
python3 "$S/run_gate.py" --task experiment-mutation --slice 0 --gate scope --actor lead --ledger "$LEDGER" --note "applicable: tests, mutation" -- true >/dev/null 2>&1
python3 "$S/run_gate.py" --task experiment-mutation --slice 0 --gate tests --actor lead --ledger "$LEDGER" -- true >/dev/null 2>&1
expect_exit 1 "объявленный mutation требует slice 0" python3 "$S/check_gates.py" --mode full --task experiment-mutation "$LEDGER"
python3 "$S/run_gate.py" --task experiment-mutation --slice 0 --gate mutation --actor lead --ledger "$LEDGER" -- true >/dev/null 2>&1
expect_exit 0 "объявленный mutation успешно выполнен" python3 "$S/check_gates.py" --mode full --task experiment-mutation "$LEDGER"

step "16. Новые выборочные автотесты и legacy traceability"
mkdir -p spec/changes/experiment
printf '# Эксперимент\n' > spec/changes/experiment/intent.md
cat > spec/changes/experiment/result.md <<'EOF'
## ADDED UC-2 Проверка результата
- **Критичность**: critical
- **Актор**: исследователь
- **Цель**: проверить результат
- **Гарантия успеха**: результат получен
- **Минимальная гарантия**: данные сохранены
- **Автотесты**: UC-2.S1
### Сценарии
- UC-2.S1 известные данные → результат верен
- UC-2.S2 неизвестная гипотеза → результат записан
EOF
expect_exit 1 "выбранный UC-2.S1 без теста блокирует" python3 "$S/spec_check.py" --change experiment --root "$P" --mode quick --require-traceability
printf 'def test_uc2s1():\n    assert True\n' > tests/test_uc2s1.py
expect_exit 0 "невыбранный UC-2.S2 не требует теста" python3 "$S/spec_check.py" --change experiment --root "$P" --mode quick --require-traceability

printf '\n\033[1mИТОГ: PASS=%d FAIL=%d (проект %s)\033[0m\n' "$PASS" "$FAIL" "$P"
[ "$FAIL" -eq 0 ]
