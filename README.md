# SentinelML

A model observability platform that monitors the behavior of your deployed machine-learning models, alerts you when their data or performance changes, retrains them when necessary, and promotes new models through a manual approval process.

## Project Description

### Why SentinelML

It is easy to think the work is finished once a machine-learning model is deployed and running. But real-world behavior changes over time, and the data a model receives can move away from the patterns it was trained on. As a result, a model that once performed well may become less reliable. These changes can be difficult to notice, especially when the correct outcomes arrive later. SentinelML was built to help teams identify changes and respond before relying on an outdated model.



### How SentinelML Works

SentinelML brings model monitoring, insights and retraining into one place. Each model has its own project, where SentinelML analyzes live prediction data against reference data. Its dashboard shows changes in input features and predictions, batch results, trends and alerts, helping users understand how the model behaves over time. When matching labels are uploaded, it also measures model performance.

For projects with retraining enabled, critical data drift or a critical performance decline can trigger retraining. Once enough labelled events are available, SentinelML runs the project's own training script in an isolated sandbox and evaluates the candidate against the current model. Eligible candidates are presented for manual approval. Once approved, the candidate is promoted in MLflow, and the production serving system can update to the approved model from the registry.
