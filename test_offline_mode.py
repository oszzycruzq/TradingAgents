from tradingagents.graph.trading_graph import TradingAgentsGraph
from tradingagents.default_config import DEFAULT_CONFIG

# Create a custom config
config = DEFAULT_CONFIG.copy()
config["online_tools"] = False  # <- DISABLE online (Finnhub) data

# Initialize the trading agent system
ta = TradingAgentsGraph(debug=True, config=config)

# Run a sample decision task
_, decision = ta.propagate("NVDA", "2024-05-10")

# Print the result
print("Decision output:")
print(decision)
