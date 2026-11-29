"""Tests for JS/TS Bailiff symbol verification in evidence.py."""

from __future__ import annotations

from pathlib import Path

from courtroom.evidence import verify_ast_citation, verify_exhibit


def test_verify_ts_and_js_symbols_and_methods(tmp_path: Path) -> None:
    ts_file = tmp_path / "src" / "checkout" / "CheckoutService.tsx"
    ts_file.parent.mkdir(parents=True)
    ts_file.write_text(
        "\n".join(
            [
                "export interface CheckoutPayload {",
                "  savedCardId?: string;",
                "  promoCode?: string;",
                "}",
                "",
                "export type PaymentMode = 'card' | 'wallet';",
                "",
                "export enum CheckoutStatus {",
                "  PENDING = 'pending',",
                "  COMPLETE = 'complete',",
                "}",
                "",
                "export const useCheckout = (initial: CheckoutPayload) => {",
                "  return { initial };",
                "};",
                "",
                "export async function submitOrder(payload: CheckoutPayload) {",
                "  return payload;",
                "}",
                "",
                "export class CheckoutService {",
                "  private readonly endpoint = '/api/checkout';",
                "",
                "  async submit(payload: CheckoutPayload) {",
                "    return payload.savedCardId;",
                "  }",
                "}",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    js_file = tmp_path / "src" / "utils" / "format.mjs"
    js_file.parent.mkdir(parents=True)
    js_file.write_text(
        "export function formatMoney(cents) {\n  return `$${(cents / 100).toFixed(2)}`;\n}\n",
        encoding="utf-8",
    )

    assert verify_ast_citation("src/checkout/CheckoutService.tsx", "CheckoutPayload", tmp_path)["status"] == "VERIFIED"
    assert verify_ast_citation("src/checkout/CheckoutService.tsx", "PaymentMode", tmp_path)["status"] == "VERIFIED"
    assert verify_ast_citation("src/checkout/CheckoutService.tsx", "CheckoutStatus", tmp_path)["status"] == "VERIFIED"
    assert verify_ast_citation("src/checkout/CheckoutService.tsx", "useCheckout", tmp_path)["status"] == "VERIFIED"
    assert verify_ast_citation("src/checkout/CheckoutService.tsx", "submitOrder", tmp_path)["status"] == "VERIFIED"
    assert verify_ast_citation("src/checkout/CheckoutService.tsx", "CheckoutService", tmp_path)["status"] == "VERIFIED"
    assert verify_ast_citation("src/checkout/CheckoutService.tsx", "CheckoutService.submit", tmp_path)["status"] == "VERIFIED"
    assert verify_ast_citation("src/checkout/CheckoutService.tsx", "L24-L26", tmp_path)["status"] == "VERIFIED"
    assert verify_ast_citation("src/utils/format.mjs", "formatMoney", tmp_path)["status"] == "VERIFIED"

    # Negative & security cases
    assert verify_ast_citation("src/checkout/CheckoutService.tsx", "CheckoutService.nonexistent", tmp_path)["status"] == "UNVERIFIED"
    assert verify_ast_citation("src/checkout/CheckoutService.tsx", "submitOrder.inner", tmp_path)["status"] == "UNVERIFIED"
    assert verify_ast_citation("src/checkout/CheckoutService.tsx", "L1-L999", tmp_path)["status"] == "UNVERIFIED"
    assert verify_ast_citation("../escape.ts", "L1", tmp_path)["status"] == "UNVERIFIED"

    exhibit_res = verify_exhibit(
        {
            "id": "E1",
            "source": "src/checkout/CheckoutService.tsx",
            "finding": "Submit preserves savedCardId",
            "ast_ref": "src/checkout/CheckoutService.tsx:CheckoutService.submit",
        },
        repo_root=tmp_path,
    )
    assert exhibit_res["status"] == "VERIFIED"


def test_unsupported_extension_still_unverified_for_symbols(tmp_path: Path) -> None:
    rs_file = tmp_path / "lib.rs"
    rs_file.write_text("pub fn main() {}\n", encoding="utf-8")
    res = verify_ast_citation("lib.rs", "main", tmp_path)
    assert res["status"] == "UNVERIFIED"
    # Line ranges remain supported on any text file inside repo_root
    assert verify_ast_citation("lib.rs", "L1", tmp_path)["status"] == "VERIFIED"
