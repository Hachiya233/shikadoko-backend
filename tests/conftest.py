import os
import sys
from pathlib import Path

# app を import する前に、テスト用の設定にする（メモリ上の SQLite）
os.environ["DATABASE_URL"] = "sqlite://"
os.environ["API_KEY"] = "test-key"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
