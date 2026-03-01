import pandas as pd
import numpy as np  
from backend.domain import transaction_logic

# 1. The Contract (Abstract Base Class)
class BankStrategy:
    """Every bank implementation must follow this structure."""
    def parse(self, file_path):
        """Orchestrates reading and normalizing."""
        df = self._read_file(file_path)
        return self._normalize(df)

    def _read_file(self, file_path):
        raise NotImplementedError

    def _normalize(self, df):
        raise NotImplementedError

# 2. The Implementations (Strategies)
class bank_aStrategy(BankStrategy):
    def _read_file(self, file_path):
        # Check file extension to decide how to read
        # file_path is actually a Streamlit UploadedFile object
        filename = getattr(file_path, "name", "").lower()
        
        if filename.endswith(".csv"):
            return pd.read_csv(file_path)
        else:
            # Default to existing Excel logic
            return pd.read_excel(file_path, header=12, skipfooter=1)

    def _normalize(self, df):
        # Normalize column names to handle case sensitivity (Money In vs Money in)
        df.columns = df.columns.str.strip()
        
        # Map columns dynamically to handle case differences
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

        # Helper to clean currency strings
        def clean_amount(val):
            if pd.isna(val): return 0.0
            if isinstance(val, (int, float)): return float(val)
            # String cleanup: remove € and ,
            s = str(val).replace("€", "").replace(",", "").strip()
            # Handle cases like "-" which might appear in Excel/CSV for zero/empty
            if s == "-" or s == "": return 0.0
            try: return float(s)
            except ValueError: return 0.0

        # Apply cleaning
        df["debit"] = df["debit_raw"].apply(clean_amount).abs()
        df["credit"] = df["credit_raw"].apply(clean_amount).abs()
        df["balance"] = df["balance_raw"].apply(clean_amount)
        
        # Date parsing
        # Excel: DD/MM/YYYY
        # CSV: DD Mon YYYY (e.g. 16 Feb 2026)
        df["date"] = pd.to_datetime(df["date_raw"], dayfirst=True, errors="coerce")
        
        df["description"] = pd.Series(df["description_raw"], dtype="string").str.strip()

        # Sort chronologically (Oldest -> Newest), with index tie-breaker
        df = transaction_logic.sort_transactions_chronologically(df, source_is_reverse_chronological=True)

        return df[["date", "debit", "credit", "description", "balance"]]


class bank_cStrategy(BankStrategy):
    def _read_file(self, file_path):
        return pd.read_csv(file_path, sep=",", decimal=".", header=0)

    def _normalize(self, df):
        # Filter for 'COMPLETED' transactions only, as others may be pending/reverted.
        df = df[df["State"] == "COMPLETED"].copy()
        
        # Ensure 'Amount' and 'Fee' are numeric, filling NaNs with 0
        df["Amount_Numeric"] = pd.to_numeric(df["Amount"], errors="coerce").fillna(0)

        # Handle 'Fee' column, which might not exist in older exports
        if 'Fee' in df.columns:
            df["Fee_Numeric"] = pd.to_numeric(df["Fee"], errors="coerce").fillna(0)
        else:
            df["Fee_Numeric"] = 0 # Treat as 0 if column is missing

        # The net amount is Amount - Fee. Fees are always a cost.
        df["Total_Amount"] = df["Amount_Numeric"] - df["Fee_Numeric"]

        # CREDIT column: Value is assigned if Total_Amount > 0, otherwise 0
        df["credit"] = np.where(df["Total_Amount"] > 0, df["Total_Amount"], 0)
        # DEBIT column: Absolute value is assigned if Total_Amount < 0, otherwise 0
        df["debit"] = np.where(df["Total_Amount"] < 0, df["Total_Amount"].abs(), 0)
        df["date"] = (
            pd.to_datetime(df["Started Date"], format="%Y-%m-%d %H:%M:%S", errors="coerce")
            .dt.normalize()
        )
        df["description"] = pd.Series(df["Description"], dtype="string").str.strip()
        df["balance"] = pd.to_numeric(df["Balance"], errors="coerce")
        # Drop original and temporary columns to avoid downstream errors
        cols_to_drop = [
            "Started Date", "Amount", "Fee", "Description", "Balance", 
            "Amount_Numeric", "Fee_Numeric", "Total_Amount", "State"
        ]
        df = df.drop(columns=[col for col in cols_to_drop if col in df.columns])

        # Sort chronologically (Oldest -> Newest), with index tie-breaker
        df = transaction_logic.sort_transactions_chronologically(df, source_is_reverse_chronological=False)

        return df[["date", "debit", "credit", "description", "balance"]]
    
class bankbstrategy(BankStrategy):
    def _read_file(self, file_path):
        return pd.read_csv(file_path, sep=";", decimal=",")

    def _normalize(self, df):
        df["date"] = pd.to_datetime(df["Date operation"],format="%d/%m/%Y", errors="coerce")
        df["debit"] = pd.to_numeric(df["Debit"], errors="coerce").fillna(0).abs()
        df["credit"] = pd.to_numeric(df["Credit"], errors="coerce").fillna(0)
        df["description"] = pd.Series(df["Libelle"], dtype="string").str.strip()

        # Sort chronologically (Oldest -> Newest), with index tie-breaker
        df = transaction_logic.sort_transactions_chronologically(df, source_is_reverse_chronological=True)

        return df[["date", "debit", "credit", "description"]]

class bank_dStrategy(BankStrategy):
    def _read_file(self, file_path):
        return pd.read_csv(file_path, sep=",", decimal=".", header=0)

    def _normalize(self, df):
        df["date"] = pd.to_datetime(df["Date"],format="%d/%m/%Y", errors="coerce")
        df["debit"] = pd.to_numeric(df["Money Out (€)"], errors="coerce").fillna(0).abs()
        df["credit"] = pd.to_numeric(df["Money In (€)"], errors="coerce").fillna(0)
        df["description"] = pd.Series(df["Description"], dtype="string").str.strip()

        # Sort chronologically (Oldest -> Newest), with index tie-breaker
        df = transaction_logic.sort_transactions_chronologically(df, source_is_reverse_chronological=True)

        return df[["date", "debit", "credit", "description"]]

# 3. The Explicit Registry
# Map the string in your JSON ("bank": "bank_c") to the Class
PARSER_REGISTRY = {
    "bank_a": bank_aStrategy,
    "bank_c": bank_cStrategy,
    "bank_b": bankbstrategy,
    "bank_d": bank_dStrategy, 
}