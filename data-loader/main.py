
import pandas as pd

def main():
    print("Testing Pandas...")

    data = {
        "name": ["Alice", "Bob", "Charlie"],
        "age": [25, 30, 35],
        "score": [85, 92, 78],
    }

    df = pd.DataFrame(data)

    print("\nDataFrame:")
    print(df)

    print("\nAverage age:", df["age"].mean())
    print("Average score:", df["score"].mean())

    print("\nPandas test successful!")

if __name__ == "__main__":
    main()