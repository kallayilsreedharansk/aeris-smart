# Contributing

Issues and pull requests are welcome, especially:

- new scenarios, faults or baselines for the simulation
- adapters for other brokers (Kafka, RabbitMQ, Azure Service Bus, Google Pub/Sub) and model providers
- results from running the prototype on real workloads

Before opening a pull request:

```bash
pip install -r requirements-dev.txt
ruff check src tests simulation
pytest
```

Please keep the core free of third-party dependencies, and keep message bodies out of decision records and logs.
