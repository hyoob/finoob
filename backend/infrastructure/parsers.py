import pandas as pd
import numpy as np
import config
from backend.domain import transaction_logic

# 1. The Contract (Abstract Base Class)
class BankStrategy:
    """Every bank statement format implementation must follow this structure."""
    def parse(self, file_path):
        """Orchestrates reading and normalizing."""
        df = self._read_file(file_path)
        return self._normalize(df)

    def _read_file(self, file_path):
        raise NotImplementedError

    def _normalize(self, df):
        raise NotImplementedError


# 2. Format Implementations (Strategies)
class EuroMoneyInOutExcelCsvStrategy(BankStrategy):
    """Parses CSV or Excel statements with Date, Description, Money In (€), Money Out (€), Balance (€)."""
    def _read_file(self, file_path):
        filename = getattr(file_path, "name", "").lower()
        if filename.endswith(".csv"):
            return pd.read_csv(file_path)
        return pd.read_excel(file_path, header=12, skipfooter=1)

    def _normalize(self, df):
        df.columns = df.columns.str.strip()
        col_map = {}
        for col in df.columns:
            c_lower = col.lower()
            if c_lower == "money in (€)":
                col_map[col] = "credit_raw"
            elif c_lower == "money out (€)":
                col_map[col] = "debit_raw"
            elif c_lower == "balance (€)":
                col_map[col] = "balance_raw"
            elif c_lower == "date":
                col_map[col] = "date_raw"
            elif c_lower == "description":
                col_map[col] = "description_raw"

        df = df.rename(columns=col_map)

        def clean_amount(val):
            if pd.isna(val):
                return 0.0
            if isinstance(val, (int, float)):
                return float(val)
            s = str(val).replace("€", "").replace(",", "").strip()
            if s == "-" or s == "":
                return 0.0
            try:
                return float(s)
            except ValueError:
                return 0.0

        df["debit"] = df["debit_raw"].apply(clean_amount).abs()
        df["credit"] = df["credit_raw"].apply(clean_amount).abs()
        df["balance"] = df["balance_raw"].apply(clean_amount)
        df["date"] = pd.to_datetime(df["date_raw"], dayfirst=True, errors="coerce")
        df["description"] = pd.Series(df["description_raw"], dtype="string").str.strip()
        df = transaction_logic.sort_transactions_chronologically(df, source_is_reverse_chronological=True)
        return df[["date", "debit", "credit", "description", "balance"]]


class CompletedAmountFeeCsvStrategy(BankStrategy):
    """Parses CSV statements with State='COMPLETED', Started Date, Amount, Fee, Description, Balance."""
    def _read_file(self, file_path):
        return pd.read_csv(file_path, sep=",", decimal=".", header=0)

    def _normalize(self, df):
        df = df[df["State"] == "COMPLETED"].copy()
        df["Amount_Numeric"] = pd.to_numeric(df["Amount"], errors="coerce").fillna(0)
        if "Fee" in df.columns:
            df["Fee_Numeric"] = pd.to_numeric(df["Fee"], errors="coerce").fillna(0)
        else:
            df["Fee_Numeric"] = 0
        df["Total_Amount"] = df["Amount_Numeric"] - df["Fee_Numeric"]
        df["credit"] = np.where(df["Total_Amount"] > 0, df["Total_Amount"], 0)
        df["debit"] = np.where(df["Total_Amount"] < 0, df["Total_Amount"].abs(), 0)
        df["date"] = (
            pd.to_datetime(df["Started Date"], format="%Y-%m-%d %H:%M:%S", errors="coerce")
            .dt.normalize()
        )
        df["description"] = pd.Series(df["Description"], dtype="string").str.strip()
        df["balance"] = pd.to_numeric(df["Balance"], errors="coerce")
        cols_to_drop = [
            "Started Date", "Amount", "Fee", "Description", "Balance",
            "Amount_Numeric", "Fee_Numeric", "Total_Amount", "State",
        ]
        df = df.drop(columns=[col for col in cols_to_drop if col in df.columns])
        df = transaction_logic.sort_transactions_chronologically(df, source_is_reverse_chronological=False)
        return df[["date", "debit", "credit", "description", "balance"]]


class FrenchSemicolonCsvStrategy(BankStrategy):
    """Parses semicolon-delimited French CSV exports (Date operation, Debit, Credit, Libelle)."""
    def _read_file(self, file_path):
        return pd.read_csv(file_path, sep=";", decimal=",")

    def _normalize(self, df):
        df["date"] = pd.to_datetime(df["Date operation"], format="%d/%m/%Y", errors="coerce")
        df["debit"] = pd.to_numeric(df["Debit"], errors="coerce").fillna(0).abs()
        df["credit"] = pd.to_numeric(df["Credit"], errors="coerce").fillna(0)
        df["description"] = pd.Series(df["Libelle"], dtype="string").str.strip()
        df = transaction_logic.sort_transactions_chronologically(df, source_is_reverse_chronological=True)
        return df[["date", "debit", "credit", "description"]]


class EuroMoneyInOutCsvStrategy(BankStrategy):
    """Parses comma-delimited CSV exports with Date, Money Out (€), Money In (€), Description."""
    def _read_file(self, file_path):
        return pd.read_csv(file_path, sep=",", decimal=".", header=0)

    def _normalize(self, df):
        df["date"] = pd.to_datetime(df["Date"], format="%d/%m/%Y", errors="coerce")
        df["debit"] = pd.to_numeric(df["Money Out (€)"], errors="coerce").fillna(0).abs()
        df["credit"] = pd.to_numeric(df["Money In (€)"], errors="coerce").fillna(0)
        df["description"] = pd.Series(df["Description"], dtype="string").str.strip()
        df = transaction_logic.sort_transactions_chronologically(df, source_is_reverse_chronological=True)
        return df[["date", "debit", "credit", "description"]]


# 3. Format Registry (generic keys + private aliases from secrets.toml)
BASE_PARSER_REGISTRY = {
    "euro_money_in_out_xlsx": EuroMoneyInOutExcelCsvStrategy,
    "completed_amount_fee_csv": CompletedAmountFeeCsvStrategy,
    "fr_semicolon_csv": FrenchSemicolonCsvStrategy,
    "euro_money_in_out_csv": EuroMoneyInOutCsvStrategy,
}


def get_parser_registry() -> dict[str, type[BankStrategy]]:
    """Returns generic CSV format keys merged with optional bank-key aliases from secrets.toml."""
    registry = dict(BASE_PARSER_REGISTRY)
    for alias, target_format in config.get_csv_parser_aliases().items():
        if target_format in BASE_PARSER_REGISTRY:
            registry[alias] = BASE_PARSER_REGISTRY[target_format]
    return registry


PARSER_REGISTRY = BASE_PARSER_REGISTRY