import pytest
from pytest_bdd import given, parsers, scenarios, then, when
from src.inventory import Stock

scenarios("../../spec/features/inventory.feature")


@pytest.fixture
def answers():
    return []


@given(parsers.parse("на складе {count:d} шт."), target_fixture="stock")
def warehouse(count):
    return Stock(count)


@when(parsers.parse("заказ {order} запрашивает {quantity:d} шт."))
def submit(stock, answers, order, quantity):
    answers.append("да" if stock.reserve(order, quantity) else "нет")


@then(parsers.parse("ответы: {expected}"))
def check_answers(answers, expected):
    assert answers == expected.split(", ")


@then(parsers.parse("свободно {count:d} шт."))
def check_available(stock, count):
    assert stock.available == count


@then(parsers.parse("за заказом {order} закреплено {count:d} шт."))
def check_reservation(stock, order, count):
    if count:
        assert stock.reservations[order] == count
    else:
        assert order not in stock.reservations
