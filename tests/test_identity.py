"""UIN and product code found by the SHAPE of the number (D65)."""
from policypilot.ingest.identity import extract_identity


def test_health_uin_even_with_a_broken_label():
    text = "UIN: my: Optima Secure - HDFHLIP25041V062425 ... HDFHLIP25041V062425"
    assert extract_identity(text)["uin"] == "HDFHLIP25041V062425"


def test_motor_uin_and_product_code_with_typo_label():
    text = "Produce Code: 3003   UIN: IRDAN115RP0013V01200203 ... IRDAN115RP0013V01200203"
    assert extract_identity(text) == {"uin": "IRDAN115RP0013V01200203", "product_code": "3003"}


def test_life_uin_skips_rider_uins():
    text = "Product UIN 101N189V03 ... rider 101B041V01 ... 101N189V03"
    assert extract_identity(text)["uin"] == "101N189V03"


def test_most_frequent_uin_wins():
    text = "IRDAN115RP0001V03201920 " * 5 + "IRDAN115RP0001V01201920 " * 2     # current vs old version
    assert extract_identity(text)["uin"] == "IRDAN115RP0001V03201920"


def test_document_without_uin():
    assert extract_identity("Master Circular on Protection of Policyholders' Interests 2024") == \
        {"uin": None, "product_code": None}