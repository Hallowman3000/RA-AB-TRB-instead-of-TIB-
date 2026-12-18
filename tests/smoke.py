"""CLI fixture generator. Deliberately synthetic and unsuitable for trading."""
from .test_integration import synthetic

if __name__ == "__main__":
    print("time_msc,bid,ask")
    for quote in synthetic(30000):
        print(quote.time_msc, quote.bid, quote.ask, sep=",")
