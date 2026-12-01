"""MLflow pyfunc wrapper for trained models that are not scikit-learn estimators (any object with predict())."""
from __future__ import annotations

import cloudpickle
import mlflow.pyfunc


class TrainedModelWrapper(mlflow.pyfunc.PythonModel):
    def load_context(self, context):
        with open(context.artifacts["model"], "rb") as model_file:
            self.model = cloudpickle.load(model_file)

    def predict(self, context, model_input, params=None):
        return self.model.predict(model_input)
