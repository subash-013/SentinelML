# SentinelML - Production ML Health Monitor

## Project Overview

SentinelML is an automated ML model monitoring and retraining system that detects data drift in production models, alerts stakeholders immediately, and automatically retrains models when performance degrades.

### The Problem We're Solving

When ML models are deployed to production, they are trained on historical data. Over time, the real-world data distribution changes (user behavior shifts, market conditions evolve, seasonal patterns emerge). The model continues running and making predictions, but its accuracy silently degrades. By the time humans notice, significant damage has been done - wrong predictions affecting real users, poor business decisions, or degraded user experience.

### What This System Does

1. **Monitors Production Data**: Continuously watches incoming production data and compares it against the training data distribution
2. **Detects Drift**: Uses statistical tests (KS Test, PSI) to identify when data has shifted significantly
3. **Alerts Immediately**: Sends Slack notifications the moment drift is detected with detailed metrics
4. **Auto-Retrains**: Automatically pulls fresh data and retrains the model
5. **Validates Before Deployment**: Compares new model vs old model and only promotes if performance improves
6. **Tracks Everything**: Logs all experiments, model versions, and drift events in MLflow
7. **Visualizes**: Provides a dashboard showing drift scores over time, model history, and alert logs

---

## Dataset: UCI Adult Income

### What is this dataset?

The UCI Adult Income dataset (also called "Census Income" dataset) contains census data from 1994. It's used to predict whether a person earns more than $50K per year based on demographic features.

### Why we chose it?

- **Clean and well-structured** - no missing values to handle
- **Mix of categorical and numerical features** - perfect for demonstrating drift
- **Real-world characteristics** - represents actual demographic data
- **Easy to simulate drift** - we can shift age distributions, education levels, or occupation patterns to simulate real-world drift
- **Binary classification** - simple to train and evaluate

### Dataset Details

**Size**: 48,842 rows, 14 features

**Features**:
- `age` - continuous (numerical)
- `workclass` - categorical (Private, Self-emp-not-inc, Self-emp-inc, Federal-gov, Local-gov, State-gov, Without-pay, Never-worked)
- `fnlwgt` - continuous (final weight, census weight)
- `education` - categorical (Bachelors, Some-college, 11th, HS-grad, Prof-school, Assoc-acdm, Assoc-voc, 9th, 7th-8th, 12th, Masters, 1st-4th, 10th, Doctorate, 5th-6th, Preschool)
- `education-num` - continuous (number of years of education)
- `marital-status` - categorical
- `occupation` - categorical
- `relationship` - categorical
- `race` - categorical
- `sex` - categorical
- `capital-gain` - continuous
- `capital-loss` - continuous
- `hours-per-week` - continuous
- `native-country` - categorical

**Target Variable**: `income` - Binary (<=50K or >50K)

**Download from**: https://archive.ics.uci.edu/dataset/2/adult

### How We Simulate Drift

To test our drift detection system, we create artificial drift by:

1. **Original Data**: First 70% of the dataset (normal distribution)
2. **Drifted Data**: 
   - Filter to change age distribution (e.g., include more people aged 50+)
   - OR change education distribution (e.g., increase proportion of college-educated)
   - OR shift occupation patterns
   
This simulates real-world scenarios like:
- A financial product that was trained on millennials but now gets Gen-Z users
- An HR model trained pre-pandemic that now sees remote work patterns
- A retail model that faces seasonal shopping behavior shifts

---

## System Architecture

┌─────────────────────────────────────────────────────────────┐
│                     PRODUCTION SIMULATION                    │
│  (simulate_production.py - sends data row-by-row)          │
└────────────────────┬────────────────────────────────────────┘
│
▼
┌─────────────────────────────────────────────────────────────┐
│                   FEATURE EXTRACTION                         │
│         (Preprocesses incoming production data)              │
└────────────────────┬────────────────────────────────────────┘
│
▼
┌─────────────────────────────────────────────────────────────┐
│                    DRIFT DETECTOR                            │
│                                                              │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐     │
│  │  KS Test     │  │     PSI      │  │  JS Divergence│     │
│  │(per feature) │  │(per feature) │  │  (overall)    │     │
│  └──────────────┘  └──────────────┘  └──────────────┘     │
│                                                              │
│  Returns: drift_detected (bool), drift_scores (dict)        │
└────────────────────┬────────────────────────────────────────┘
│
▼
┌───────────┴───────────┐
│                       │
No Drift                 Drift Detected
│                       │
▼                       ▼
Continue              ┌─────────────────┐
Monitoring            │  ALERT SYSTEM   │
│  (alerting.py)  │
│                 │
│  • Slack webhook│
│  • Log to DB    │
│  • Timestamp    │
└────────┬────────┘
│
▼
┌─────────────────┐
│ RETRAIN PIPELINE│
│(retrain_pipeline│
│     .py)        │
│                 │
│ 1. Pull fresh   │
│    data         │
│ 2. Retrain model│
│ 3. Log to MLflow│
└────────┬────────┘
│
▼
┌─────────────────┐
│MODEL VALIDATION │
│                 │
│ Compare:        │
│ new_acc vs      │
│ old_acc         │
└────────┬────────┘
│
┌─────────────┴─────────────┐
│                           │
Worse or Same                 Better
│                           │
▼                           ▼
Keep Old Model              Promote New Model
(Update production)
│
▼
┌─────────────────┐
│   DASHBOARD     │
│  (dashboard.py) │
│                 │
│ • Drift scores  │
│ • Model history │
│ • Alert log     │
│ • Graphs        │
└─────────────────┘

---

## Technical Requirements

### Core Technologies

- **Python 3.9+**
- **pandas** - data manipulation
- **numpy** - numerical operations
- **scikit-learn** - ML models and metrics
- **scipy** - statistical tests
- **evidently** - drift detection library (optional, for comparison)
- **mlflow** - experiment tracking and model registry
- **fastapi** - REST API (optional, for production simulation)
- **streamlit** - dashboard
- **requests** - Slack webhooks
- **pyyaml** - configuration management

### Statistical Tests to Implement

**1. Kolmogorov-Smirnov (KS) Test**
- **Purpose**: Tests if two samples come from the same distribution
- **When to use**: For numerical features (age, hours-per-week, etc.)
- **Output**: p-value (if p < 0.05, distributions are significantly different)
- **Implementation**: `scipy.stats.ks_2samp(reference_data, current_data)`

**2. Population Stability Index (PSI)**
- **Purpose**: Measures how much a feature distribution has shifted
- **When to use**: For both numerical and categorical features
- **Formula**:

PSI = Σ (actual% - expected%) × ln(actual% / expected%)

- **Interpretation**:
  - PSI < 0.1: No significant change
  - 0.1 ≤ PSI < 0.2: Moderate change
  - PSI ≥ 0.2: Significant change (requires action)

**3. Jensen-Shannon Divergence (Optional)**
- **Purpose**: Measures similarity between two probability distributions
- **When to use**: Overall dataset drift
- **Range**: 0 (identical) to 1 (completely different)

---

## Project Structure

sentinelml/
│
├── data/
│   ├── raw/
│   │   ├── adult.data          # Original UCI dataset
│   │   └── adult.test          # Test set
│   ├── processed/
│   │   ├── train.csv           # Processed training data
│   │   ├── test.csv            # Processed test data
│   │   └── drifted.csv         # Artificially drifted data
│   └── production_logs/
│       └── incoming_data.csv   # Simulated production stream
│
├── models/
│   ├── baseline_model.pkl      # Initial trained model
│   └── retrained/              # Folder for retrained models
│       ├── model_v2.pkl
│       └── model_v3.pkl
│
├── src/
│   ├── init.py
│   ├── data_preparation.py     # Load and preprocess data
│   ├── train_baseline.py       # Train initial model
│   ├── drift_detector.py       # Core drift detection logic
│   ├── simulate_production.py  # Simulate production data stream
│   ├── alerting.py             # Slack webhook integration
│   ├── retrain_pipeline.py     # Auto retraining logic
│   ├── model_validator.py      # Compare old vs new model
│   └── dashboard.py            # Streamlit dashboard
│
├── tests/
│   ├── test_drift_detector.py
│   ├── test_data_preparation.py
│   └── test_retrain_pipeline.py
│
├── config/
│   └── config.yaml             # Configuration file
│
├── logs/
│   └── drift_events.json       # Log of all drift events
│
├── mlruns/                     # MLflow tracking directory
│
├── notebooks/                  # Jupyter notebooks for exploration
│   └── 01_data_exploration.ipynb
│
├── requirements.txt
├── README.md
├── REQUIREMENTS.md             # This file
└── .gitignore

---

## Detailed Module Specifications

### 1. data_preparation.py

**Purpose**: Load and preprocess the UCI Adult dataset

**Functions to implement**:

```python
def load_raw_data(filepath: str) -> pd.DataFrame:
    """
    Load raw UCI Adult dataset
    
    Args:
        filepath: Path to adult.data or adult.test
        
    Returns:
        DataFrame with proper column names
    """
    pass

def preprocess_data(df: pd.DataFrame) -> pd.DataFrame:
    """
    Preprocess data:
    - Handle '?' missing values
    - Encode categorical variables (one-hot or label encoding)
    - Normalize numerical features
    - Split features and target
    
    Args:
        df: Raw dataframe
        
    Returns:
        Preprocessed dataframe ready for modeling
    """
    pass

def create_drifted_dataset(df: pd.DataFrame, drift_type: str = "age") -> pd.DataFrame:
    """
    Create artificially drifted dataset
    
    Args:
        df: Original dataframe
        drift_type: Type of drift to simulate ("age", "education", "occupation")
        
    Returns:
        DataFrame with shifted distribution
        
    Examples:
        - "age": Filter to increase proportion of people aged 50+
        - "education": Increase proportion with college degrees
        - "occupation": Shift from blue-collar to white-collar jobs
    """
    pass
```

---

### 2. train_baseline.py

**Purpose**: Train the initial baseline model

**What it should do**:
1. Load preprocessed training data
2. Split into train/validation sets (80/20)
3. Train a Random Forest Classifier (or Logistic Regression)
4. Evaluate on validation set
5. Save model to `models/baseline_model.pkl`
6. Log experiment to MLflow with:
   - Parameters (n_estimators, max_depth, etc.)
   - Metrics (accuracy, precision, recall, F1)
   - Model artifact

**Expected Output**:

Training baseline model...
Train accuracy: 0.867
Validation accuracy: 0.854
Model saved to: models/baseline_model.pkl
MLflow run ID: abc123def456

---

### 3. drift_detector.py

**Purpose**: Core drift detection logic

**Class to implement**:

```python
class DriftDetector:
    """
    Detects drift in production data using statistical tests
    """
    
    def __init__(self, reference_data: pd.DataFrame, threshold_ks: float = 0.05, threshold_psi: float = 0.2):
        """
        Initialize detector with reference (training) data
        
        Args:
            reference_data: Training data to compare against
            threshold_ks: p-value threshold for KS test
            threshold_psi: PSI threshold for drift detection
        """
        self.reference_data = reference_data
        self.threshold_ks = threshold_ks
        self.threshold_psi = threshold_psi
        self.feature_names = reference_data.columns.tolist()
        
    def detect_drift(self, current_data: pd.DataFrame) -> Dict:
        """
        Run drift detection on current production data
        
        Args:
            current_data: Recent production data batch
            
        Returns:
            {
                "drift_detected": bool,
                "drift_scores": {
                    "feature1": {"ks_pvalue": 0.03, "psi": 0.25},
                    "feature2": {"ks_pvalue": 0.87, "psi": 0.05},
                    ...
                },
                "drifted_features": ["feature1", "feature3"],
                "timestamp": "2024-05-13T10:30:00"
            }
        """
        pass
    
    def ks_test(self, feature_name: str, current_data: pd.DataFrame) -> float:
        """
        Kolmogorov-Smirnov test for a single feature
        
        Returns:
            p-value (lower = more drift)
        """
        pass
    
    def calculate_psi(self, feature_name: str, current_data: pd.DataFrame) -> float:
        """
        Calculate Population Stability Index for a single feature
        
        Returns:
            PSI score (higher = more drift)
        """
        pass
```

---

### 4. simulate_production.py

**Purpose**: Simulate a production data stream

**What it should do**:
1. Load the test dataset
2. Send data row-by-row with a time delay (e.g., 1 row per second)
3. After N rows, switch to the drifted dataset
4. Save incoming data to `data/production_logs/incoming_data.csv`
5. Optionally send data via API endpoint (if using FastAPI)

**Script behavior**:

Starting production simulation...
[00:00] Sending row 1/1000 - Normal data
[00:01] Sending row 2/1000 - Normal data
...
[05:00] Sending row 300/1000 - Normal data
[05:01] === DRIFT INJECTED === Switching to drifted dataset
[05:02] Sending row 301/1000 - Drifted data
...


**Command to run**:
```bash
python src/simulate_production.py --batch-size 100 --delay 0.5 --inject-drift-after 300
```

---

### 5. alerting.py

**Purpose**: Send alerts when drift is detected

**Functions to implement**:

```python
def send_slack_alert(webhook_url: str, drift_info: Dict) -> bool:
    """
    Send Slack notification
    
    Args:
        webhook_url: Slack webhook URL from config
        drift_info: Dictionary from drift_detector.detect_drift()
        
    Returns:
        True if sent successfully
        
    Message format:
        🚨 **Drift Detected in Production Model**
        
        **Time**: 2024-05-13 10:30:00
        **Drifted Features**: age, education-num
        
        **Drift Scores**:
        - age: PSI = 0.28 (KS p-value: 0.01)
        - education-num: PSI = 0.22 (KS p-value: 0.03)
        
        **Action**: Auto-retraining initiated
    """
    pass

def log_drift_event(drift_info: Dict, log_file: str = "logs/drift_events.json"):
    """
    Log drift event to JSON file for dashboard
    
    Args:
        drift_info: Dictionary from drift_detector.detect_drift()
        log_file: Path to log file
    """
    pass
```

---

### 6. retrain_pipeline.py

**Purpose**: Automatically retrain model on fresh data

**What it should do**:
1. Pull recent production data (last N rows)
2. Combine with original training data (optional)
3. Retrain the model with same hyperparameters
4. Log experiment to MLflow
5. Save new model with timestamp: `models/retrained/model_v2_20240513.pkl`

**Functions to implement**:

```python
def retrain_model(fresh_data_path: str, model_type: str = "random_forest") -> str:
    """
    Retrain model on fresh data
    
    Args:
        fresh_data_path: Path to recent production data
        model_type: Type of model to train
        
    Returns:
        Path to newly trained model
    """
    pass

def trigger_retraining(drift_info: Dict):
    """
    Main function that orchestrates retraining
    
    Steps:
        1. Load fresh data
        2. Retrain model
        3. Validate new model
        4. Promote if better
        5. Log everything to MLflow
    """
    pass
```

---

### 7. model_validator.py

**Purpose**: Compare new model vs old model

**Functions to implement**:

```python
def validate_model(new_model_path: str, old_model_path: str, test_data: pd.DataFrame) -> Dict:
    """
    Compare two models on same test set
    
    Args:
        new_model_path: Path to newly trained model
        old_model_path: Path to current production model
        test_data: Holdout test set
        
    Returns:
        {
            "old_model": {
                "accuracy": 0.854,
                "precision": 0.83,
                "recall": 0.81,
                "f1": 0.82
            },
            "new_model": {
                "accuracy": 0.871,
                "precision": 0.87,
                "recall": 0.84,
                "f1": 0.85
            },
            "should_promote": True,
            "improvement": 0.017  # 1.7% improvement
        }
    """
    pass

def promote_model(new_model_path: str):
    """
    Promote new model to production
    
    Args:
        new_model_path: Path to validated new model
        
    Actions:
        1. Copy to models/baseline_model.pkl (overwrite production model)
        2. Archive old model to models/archive/
        3. Update MLflow model registry
        4. Log promotion event
    """
    pass
```

---

### 8. dashboard.py

**Purpose**: Streamlit dashboard to visualize everything

**Sections to build**:

**Section 1: Real-time Drift Monitoring**
- Line chart showing drift scores over time for each feature
- Color-coded: Green (no drift), Yellow (moderate), Red (severe)
- Current model status badge: "Healthy" or "Degraded" or "Retraining"

**Section 2: Feature Drift Heatmap**
- Heatmap showing PSI scores for all features over time
- X-axis: Time windows
- Y-axis: Features
- Color intensity: Drift severity

**Section 3: Model Performance History**
- Table showing all model versions with:
  - Version number
  - Timestamp
  - Accuracy
  - Trigger reason (baseline / drift_detected / scheduled)
  - Status (active / archived)

**Section 4: Alert Log**
- Table of all drift events:
  - Timestamp
  - Drifted features
  - PSI scores
  - Action taken
  - Retraining outcome

**Section 5: Controls**
- Button: "Start Monitoring"
- Button: "Stop Monitoring"
- Button: "Inject Drift" (for demo purposes)
- Slider: "Drift Threshold (PSI)"

**Command to run**:
```bash
streamlit run src/dashboard.py
```

---

## Configuration File (config.yaml)

```yaml
# Data paths
data:
  raw_data: "data/raw/adult.data"
  processed_train: "data/processed/train.csv"
  processed_test: "data/processed/test.csv"
  drifted_data: "data/processed/drifted.csv"
  production_logs: "data/production_logs/incoming_data.csv"

# Model settings
model:
  type: "random_forest"
  hyperparameters:
    n_estimators: 100
    max_depth: 10
    random_state: 42
  baseline_path: "models/baseline_model.pkl"
  retrained_dir: "models/retrained/"

# Drift detection settings
drift_detection:
  window_size: 100  # Number of recent rows to check
  check_interval: 60  # Seconds between checks
  thresholds:
    ks_pvalue: 0.05
    psi: 0.2

# Alerting
alerting:
  slack_webhook: "https://hooks.slack.com/services/YOUR/WEBHOOK/URL"
  enable_slack: true
  log_file: "logs/drift_events.json"

# MLflow
mlflow:
  tracking_uri: "file:./mlruns"
  experiment_name: "SentinelML"

# Retraining
retraining:
  auto_trigger: true
  min_accuracy_improvement: 0.01  # Promote only if 1%+ better
  validation_split: 0.2
```

---

## Step-by-Step Implementation Flow

### Phase 1: Data Setup (Days 1-2)

1. Download UCI Adult dataset
2. Implement `data_preparation.py`:
   - `load_raw_data()`
   - `preprocess_data()`
   - `create_drifted_dataset()`
3. Generate processed files:
   - `train.csv`
   - `test.csv`
   - `drifted.csv`
4. Verify data quality

**Test**: Load data and print shapes, verify drift in drifted dataset

---

### Phase 2: Baseline Model (Days 3-4)

1. Implement `train_baseline.py`
2. Train Random Forest classifier
3. Set up MLflow tracking
4. Log experiment with metrics
5. Save model

**Test**: Load saved model and make predictions, check MLflow UI

---

### Phase 3: Drift Detection Engine (Days 5-8)

1. Implement `DriftDetector` class in `drift_detector.py`:
   - `ks_test()`
   - `calculate_psi()`
   - `detect_drift()`
2. Write unit tests in `tests/test_drift_detector.py`
3. Test on normal vs drifted data

**Test**: Run detector on drifted data, verify it catches the drift

---

### Phase 4: Production Simulation (Days 9-10)

1. Implement `simulate_production.py`
2. Add CLI arguments (batch size, delay, drift injection point)
3. Test streaming data row-by-row
4. Verify drift injection works

**Test**: Run simulation and watch data stream, confirm drift injection

---

### Phase 5: Alerting System (Days 11-12)

1. Set up Slack webhook (free Slack workspace)
2. Implement `alerting.py`:
   - `send_slack_alert()`
   - `log_drift_event()`
3. Test alert sending

**Test**: Manually trigger alert, verify Slack message received

---

### Phase 6: Auto Retraining (Days 13-18)

1. Implement `retrain_pipeline.py`:
   - `retrain_model()`
   - `trigger_retraining()`
2. Implement `model_validator.py`:
   - `validate_model()`
   - `promote_model()`
3. Connect all pieces together
4. Test end-to-end flow

**Test**: Inject drift → verify alert → check retraining → verify new model promoted

---

### Phase 7: Dashboard (Days 19-24)

1. Implement Streamlit dashboard in `dashboard.py`
2. Build all 5 sections
3. Add controls for demo
4. Make it visually clean

**Test**: Run dashboard, verify all charts update, test controls

---

### Phase 8: Integration & Testing (Days 25-30)

1. Write comprehensive tests for all modules
2. Run full end-to-end test:
   - Start monitoring
   - Inject drift
   - Verify alert
   - Verify retraining
   - Verify promotion
   - Check dashboard updates
3. Fix bugs
4. Optimize performance

---

### Phase 9: Documentation (Days 31-35)

1. Write detailed README.md with:
   - Project overview
   - Architecture diagram
   - Setup instructions
   - Usage examples
   - Screenshots
2. Add code comments
3. Document config options

---

### Phase 10: Demo & Polish (Days 36-40)

1. Record screen demo video (2-3 minutes):
   - Show normal monitoring
   - Inject drift
   - Show alert in Slack
   - Show dashboard detecting drift
   - Show auto retraining
   - Show new model promoted
2. Create architecture diagram (draw.io or similar)
3. Write blog post about the project
4. Final code cleanup

---

## Success Criteria

The project is complete when:

✅ Drift detection correctly identifies when data has shifted
✅ Alerts are sent to Slack within 1 minute of drift detection
✅ Retraining completes successfully and logs to MLflow
✅ New model is validated and promoted only if better
✅ Dashboard shows real-time drift scores and model history
✅ End-to-end flow works without manual intervention
✅ Code is clean, tested, and documented
✅ Demo video clearly shows the system working

---

## Metrics to Measure

For your resume, measure these:

1. **Detection Speed**: Time from drift occurrence to alert (target: < 3 minutes)
2. **Model Improvement**: Accuracy gain after retraining (expect 2-5%)
3. **Automation Level**: % of drift events that triggered successful retraining (target: 100%)
4. **Drift Detection Accuracy**: True positive rate on simulated drift (target: > 95%)

---

## Common Pitfalls to Avoid

1. **Don't over-engineer initially** - Start simple, add complexity later
2. **Test each module independently** - Don't build everything then test
3. **Use small data samples first** - Test with 1000 rows before full dataset
4. **Version control from day 1** - Git commit after every working feature
5. **Don't skip MLflow** - It's critical for the "production-ready" feel
6. **Make drift obvious in testing** - Use extreme distribution shifts initially

---

## Extensions (If Time Permits)

After core system works, consider:

1. **Multiple drift detection algorithms** - Add ADWIN, Page-Hinkley
2. **Model performance monitoring** - Track accuracy degradation over time
3. **A/B testing support** - Compare old vs new model in production
4. **API endpoint** - FastAPI server to receive production data
5. **Docker containerization** - Package entire system
6. **Cloud deployment** - Deploy on AWS/GCP with real streaming

---

## Questions to Ask AI Assistant While Building

When implementing this with an AI assistant, ask:

- "Implement the KS test function in drift_detector.py"
- "Write unit tests for the PSI calculation"
- "Create a Slack webhook integration that sends formatted alerts"
- "Build a Streamlit line chart showing drift scores over time"
- "Write a function to create artificially drifted data by shifting age distribution"
- "Implement model validation logic that compares accuracy, precision, and recall"
- "Create an MLflow experiment tracking setup for this project"

---

## Final Checklist Before Calling It Done

- [ ] Code runs without errors end-to-end
- [ ] All tests pass
- [ ] README.md is comprehensive
- [ ] Demo video is recorded and uploaded
- [ ] MLflow UI shows experiment history
- [ ] Slack alerts work reliably
- [ ] Dashboard is clean and functional
- [ ] GitHub repo is public and well-organized
- [ ] Blog post is published
- [ ] You can explain every design decision in an interview

---

## This Project Demonstrates

To an admissions committee, this shows:

✅ **Production ML experience** - You understand deployment challenges
✅ **Statistical knowledge** - KS test, PSI, distribution analysis
✅ **Systems thinking** - Multiple components working together
✅ **MLOps skills** - Monitoring, retraining, validation, tracking
✅ **Engineering discipline** - Testing, logging, configuration management
✅ **Problem-solving** - Identified a real gap and filled it
✅ **Communication** - Can explain complex systems clearly

This is a complete, production-grade ML engineering project.

1. SETUP
   Download data → Clean it → Create drifted version → Train baseline model

2. MONITORING LOOP (Runs continuously)
   Production data comes in → Check for drift every 100 rows
   
3. IF DRIFT DETECTED
   Send Slack alert → Pull fresh data → Retrain model → Validate new model
   
4. IF NEW MODEL IS BETTER
   Promote to production → Log everything → Update dashboard
   
5. IF NEW MODEL IS WORSE
   Keep old model → Log the attempt → Continue monitoring

6. DASHBOARD
   Shows everything happening in real-time