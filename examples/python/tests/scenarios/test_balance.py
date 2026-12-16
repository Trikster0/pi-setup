from pytest_bdd import given, scenarios, then, when
from src.account import deposit

scenarios("../../spec/features/balance.feature")


@given("на счёте десять рублей", target_fixture="balance")
def initial_balance():
    return 10


@when("поступает пять рублей", target_fixture="updated")
def credit(balance):
    return deposit(balance, 5)


@then("на счёте пятнадцать рублей")
def check_balance(updated):
    assert updated == 15
