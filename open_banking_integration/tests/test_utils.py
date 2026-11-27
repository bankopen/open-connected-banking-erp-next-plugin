import unittest

from open_banking_integration.utils import (
    classify_status, derive_status, display_name, extract_list, norm_status, redact, to_amount,
)


class TestUtils(unittest.TestCase):
    def test_extract_list(self):
        self.assertEqual(extract_list([{"a": 1}], "x"), [{"a": 1}])
        self.assertEqual(extract_list({"x": [1, 2]}, "x"), [1, 2])
        self.assertEqual(extract_list({"y": [1]}, "x"), [])
        self.assertEqual(extract_list(None, "x"), [])

    def test_display_name(self):
        self.assertEqual(display_name({"account_name": "  TEST BENEFICIARY"}), "TEST BENEFICIARY")
        self.assertEqual(display_name({"identifier": "Test Identifier"}), "Test Identifier")
        self.assertEqual(
            display_name({"account_number": "***********0000", "ifsc": "UTIB0000000"}), "AXIS ****0000")
        self.assertEqual(display_name({"ifsc": "ICIC0000000"}), "ICICI (pending link)")

    def test_redact(self):
        body = {"otp": "123456", "lines": [{"account_number": "123", "amount": 5}]}
        out = redact(body)
        self.assertEqual(out["otp"], "***")
        self.assertEqual(out["lines"][0]["account_number"], "***")
        self.assertEqual(out["lines"][0]["amount"], 5)
        self.assertEqual(body["otp"], "123456")

    def test_redact_key_spellings(self):
        """Masking is on the normalised key, so casing and separators do not matter."""
        body = {
            "accountNumber": "123456789", "Bank-Account-No": "987654321",
            "transaction_token": "tok", "Authorization": "Bearer a:b",
            "beneficiary_account_number": "111", "bank_account_id": "acc_1",
            "vendor_name": "A Supplier", "ifsc": "ICIC0000000",
        }
        out = redact(body)
        for key in ("accountNumber", "Bank-Account-No", "transaction_token",
                    "Authorization", "beneficiary_account_number"):
            self.assertEqual(out[key], "***", key)
        # Open's opaque account id and plain display fields stay readable.
        self.assertEqual(out["bank_account_id"], "acc_1")
        self.assertEqual(out["vendor_name"], "A Supplier")
        self.assertEqual(out["ifsc"], "ICIC0000000")

    def test_to_amount(self):
        self.assertEqual(to_amount("25,47,823.45"), 2547823.45)
        self.assertIsNone(to_amount(None))
        self.assertIsNone(to_amount("abc"))


class TestStatus(unittest.TestCase):
    def test_norm(self):
        self.assertEqual(norm_status("Pending From Bank / OTP Initiated"), "pending_from_bank_otp_initiated")
        self.assertEqual(norm_status(None), "")

    def test_classify(self):
        for s, c in [("success", "Paid"), ("Success", "Paid"), ("failed", "Failed"), ("returned", "Failed"),
                     ("request_initiated", "In Progress"), ("pending_from_bank", "In Progress"),
                     ("sent_to_beneficiary", "In Progress"), ("invalid_otp", "Action Needed"),
                     ("token_expired", "Action Needed"), ("COMPLETED", "Review"), ("", "Review"),
                     ("something_new", "Review")]:
            self.assertEqual(classify_status(s), c, s)

    def test_derive(self):
        self.assertEqual(derive_status(["Failed"], "initiated"), "Failed")
        self.assertEqual(derive_status(["Paid"], "initiated"), "Awaiting OTP")
        self.assertEqual(derive_status(["Paid", "Paid"], "submitted"), "Completed")
        self.assertEqual(derive_status(["Paid", "Failed"], "submitted"), "Partially Completed")
        self.assertEqual(derive_status(["Paid", "In Progress"], "submitted"), "Submitted")
        self.assertEqual(derive_status(["In Progress"], "unknown"), "Needs Review")
        self.assertEqual(derive_status(["Review"], "submitted"), "Needs Review")
        self.assertEqual(derive_status(["Action Needed"], "submitted"), "Needs Review")
        self.assertEqual(derive_status(["Cancelled"], "submitted"), "Cancelled")


if __name__ == "__main__":
    unittest.main()
