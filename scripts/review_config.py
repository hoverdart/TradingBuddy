"""Print unresolved experiment decisions without accessing datasets or credentials."""

from pathlib import Path

from tradingbuddy.config import read_config, unresolved_fields


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    print("Configuration review only. Strategy execution remains disabled.")
    print("Null values require an explicit decision, including intentional disabled policies.")
    for name in ("experiment_v0.yaml", "risk_v0.yaml", "instrument_screen_v0.yaml"):
        fields = unresolved_fields(read_config(root / "configs" / name))
        print(f"\n{name}: {len(fields)} unresolved fields")
        for field in fields:
            print(f"  - {field}")
    print("\nThis inventory does not validate completeness or approve a phase transition.")
    print("Collection evidence, user approval, and separate Phase 2 approval are still required.")


if __name__ == "__main__":
    main()
