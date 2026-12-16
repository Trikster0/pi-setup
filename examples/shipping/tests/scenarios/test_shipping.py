from pytest_bdd import given, parsers, scenarios, then, when
from src.shipping import shipping_fee

scenarios("../../spec/features/shipping.feature")


@given(parsers.parse("сумма заказа {total:d} ₽"), target_fixture="subtotal")
def order(total):
    return total


@when("покупатель запрашивает стоимость доставки", target_fixture="fee")
def quote(subtotal):
    return shipping_fee(subtotal)


@then(parsers.parse("доставка стоит {expected:d} ₽"))
def check_fee(fee, expected):
    assert fee == expected
