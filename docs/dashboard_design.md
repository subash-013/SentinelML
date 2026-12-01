# SentinelML Dashboard Layout Structure

## Overall Layout

The dashboard should follow a full-screen two-panel layout.

The left side of the screen must contain a full-height collapsible sidebar.

The sidebar should start from the very top of the page and extend till the bottom of the screen.

The main dashboard content area should occupy the remaining right-side space.

---

# Main Layout Structure

--------------------------------------------------------------
|                        FULL SCREEN                          |
--------------------------------------------------------------
|                                                            |
|  Sidebar               | Main Dashboard Area               |
|  (Full Height)         |                                   |
|                        |  SentinelML Dashboard             |
|                        |  Monitoring Status Indicator      |
|                        |  Subtitle                         |
|                        |                     Start Monitor |
|                        |                            Refresh|
|                        |---------------------------------- |
|                        |  Section 1: System Metrics        |
|                        |---------------------------------- |
|                        |  Section 2: Global Charts         |
|                        |---------------------------------- |
|                        |  Section 3: Feature Importance    |
|                        |---------------------------------- |
|                        |  Section 4: Batch Metrics         |
|                        |---------------------------------- |
|                        |  Section 5: History               |
|                        |                                   |
|                        |                                   |
--------------------------------------------------------------

---

# Sidebar Design

The sidebar must remain fixed on the left side of the screen.

The sidebar should contain:

- Auto Refresh Section
- Drift Thresholds Section
- Batch Configuration Section

The sidebar should remain collapsible exactly like the existing implementation.

The sidebar must cover the entire left vertical portion of the screen.

---

# Sidebar Components

## Auto Refresh Section
- Auto Refresh Toggle
- Refresh Interval Slider

## Drift Thresholds Section
- PSI Alert Threshold
- KS p-value Threshold
- Chi-Square p-value Threshold

## Batch Configuration Section
- Batch Size Input

---

# Sidebar Interaction Logic

## Before Monitoring Starts

Before clicking the Start Monitor button:

- All sidebar controls should remain enabled
- User should be able to modify all configuration values
- Refresh button should remain disabled by default

### Editable Components
- Auto Refresh Toggle
- Refresh Interval Slider
- PSI Threshold
- KS Threshold
- Chi-Square Threshold
- Batch Size Input

---

## After Clicking Start Monitor

Once the user clicks the Start Monitor button:

- Monitoring process should start
- All sidebar configuration inputs should become disabled
- Refresh button should become enabled
- Start Monitor button should change to Stop Monitor

The same button should be used to:
- Start monitoring
- Stop monitoring

---

## While Monitoring is Active

When monitoring is active:

- Sidebar inputs must remain locked/disabled
- User should not be able to modify threshold values
- User should not be able to modify batch size
- User should not be able to modify refresh configuration

---

## After Clicking Stop Monitor

When the Stop Monitor button is clicked:

- Monitoring process should stop
- Sidebar inputs should become editable again
- Refresh button should become disabled again
- Stop Monitor button should revert back to Start Monitor

---

# Dashboard Header

Keep the existing title and subtitle.

## Title
SentinelML Dashboard

## Subtitle
Automated ML Model Health Monitor & Auto-Retrainer

---

# Monitoring Status Indicator

Beside the dashboard title, show a real-time monitoring status indicator.

## When Monitoring is Active

Display:
- Active monitoring badge
- Green status indicator

Example texts:
- Monitoring Active
- Monitoring Running
- Live Monitoring Enabled

---

## When Monitoring is Stopped

Display:
- Inactive monitoring badge
- Grey or red indicator

Example texts:
- Monitoring Stopped
- Monitoring Inactive

---

# Header Controls

On the top-right side of the dashboard:

## Primary Button
Dynamic button behavior:

### Initial State
Start Monitor

### After Starting
Stop Monitor

The same button should toggle monitoring state.

---

## Refresh Button

### Default State
Disabled

### Enabled State
Enabled only when monitoring starts

### Position
Displayed below the Start/Stop Monitor button

---

# Dashboard Sections

The dashboard should contain 5 collapsible sections.

## Sections
1. System Metrics
2. Global Charts
3. Feature Importance
4. Batch Metrics
5. History

Each section should:
- Be collapsible
- Be expandable
- Remain modular
- Maintain clean spacing

---

# UI Design Style

- Modern dark enterprise theme
- Minimalistic design
- Clean spacing
- Responsive layout
- Professional MLOps monitoring appearance

---

# Important Layout Requirements

- Sidebar must cover the full left height of the screen
- Main content should occupy the remaining width
- Keep the layout modular and scalable
- Avoid overcrowding the header area
- Maintain proper spacing between sections
- Keep sections vertically stacked
- Use smooth button state transitions
- Clearly show monitoring state changes visually


# Section 1 — System Metrics

## Section Behavior

The System Metrics section should always remain visible.

This section should NOT be collapsible.

This section should remain fixed at the top of the dashboard content area below the dashboard header.

---

# Section Layout

The section should contain a horizontal metrics container/card layout similar to the provided handwritten design.

All metric cards should appear in a single row.

The section should have:
- Clean spacing
- Equal alignment
- Proper padding
- Responsive behavior

---

# System Metrics Layout Structure

--------------------------------------------------------------
|                    System Metrics                           |
--------------------------------------------------------------
|                                                            |
| Total Drift Events | Model Version | Current Model | Status|
|                                                            |
|        60          |      110      |  Baseline-V1 | Healthy|
|                                                            |
--------------------------------------------------------------

---

# Metrics To Display

## Metric 1 — Total Drift Events

### Purpose
Displays the total number of drift events detected.

### Example Value
60

---

## Metric 2 — Model Version

### Purpose
Displays the currently tracked model version number.

### Example Value
110

---

## Metric 3 — Current Model

### Purpose
Displays the currently active deployed model name.

### Example Value
Baseline-V1

---

## Metric 4 — System Status

### Purpose
Displays the current health status of the monitoring system.

### Example Value
Healthy

---

# UI Styling

## Design Style
- Modern dark theme
- Card-based layout
- Minimalistic appearance
- Enterprise monitoring UI style

---

# Metric Card Design

Each metric should contain:
- Metric title on top
- Large metric value below
- Proper spacing between metrics

---

# Status Indicator

The System Status metric should include:
- Small colored circular indicator
- Status text beside it

## Healthy State
- Green indicator
- Healthy text

## Warning State
- Orange indicator
- Warning text

## Critical State
- Red indicator
- Critical text

---

# Layout Requirements

- Keep all metrics aligned in a single row
- Maintain equal spacing between metric cards
- Ensure responsive scaling for different screen sizes
- Use slightly larger font for metric values
- Keep section visually separated from other sections
- Add subtle border or container background for section distinction

---

# Positioning Requirements

The System Metrics section should appear directly below:
- Dashboard Title
- Subtitle
- Monitoring Status Indicator
- Start/Stop Monitor Button
- Refresh Button

This section should always remain expanded and visible.

# Section 2 — Global Charts

## Section Behavior

The Global Charts section should remain collapsible and expandable.

This section is used to visualize overall drift analysis and monitoring trends across batches and model versions.

The section should contain 4 major line charts arranged in a clean dashboard grid layout.

---

# Overall Layout Structure

The section should use a balanced 2x2 grid layout.

Recommended layout:

--------------------------------------------------------------
|                    Global Charts                            |
--------------------------------------------------------------
|                                                            |
|  Data Drift Chart        |  Prediction Drift Chart         |
|        (50%)             |           (50%)                 |
|                                                            |
--------------------------------------------------------------
|                                                            |
|  Model Performance       |  Dynamic Feature Drift Chart    |
|        (50%)             |           (50%)                 |
|                                                            |
--------------------------------------------------------------

---

# Grid Alignment Recommendation

All 4 charts should have:
- Equal width
- Equal height
- Proper spacing between containers
- Consistent padding
- Responsive resizing

Recommended approach:
- Use 2 columns
- First row → 2 charts
- Second row → 2 charts

This is the cleanest and most balanced enterprise dashboard layout.

---

# Chart 1 — Data Drift vs Batch

## Position
Top Left

## Width
50%

## Purpose
Displays overall data drift trend across batches.

## X-Axis
Batch Number

## Y-Axis
Drift Score

## Visualization
- Line chart
- Threshold line
- Warning line

## Additional Elements
- PSI threshold marker
- Warning threshold marker

---

# Chart 2 — Prediction Drift vs Batch

## Position
Top Right

## Width
50%

## Purpose
Displays prediction drift trend across batches.

## X-Axis
Batch Number

## Y-Axis
Prediction Drift Score

## Visualization
- Line chart
- Threshold line
- Warning line

## Additional Elements
- Drift threshold indicator
- Warning threshold indicator

---

# Chart 3 — Model Performance vs Version

## Position
Bottom Left

## Width
50%

## Purpose
Displays model performance changes across model versions.

## X-Axis
Model Versions
Examples:
- V1
- V2
- V3

## Y-Axis
Performance Metric

## Suggested Metrics
- Accuracy
- F1 Score
- Precision
- Recall

## Visualization
- Line chart
- Performance trend analysis

---

# Chart 4 — Dynamic Feature Drift Chart

## Position
Bottom Right

## Width
50%

## Purpose

This is a fully dynamic interactive chart where the user can:
- Select drift metric type
- Select features
- Visualize feature-wise drift trends over batches

This chart is the primary exploratory analytics chart in the dashboard.

---

# Dynamic Chart Controls

The controls should appear above the chart.

---

# Control 1 — Drift Metric Selector

## Type
Dropdown / Selectbox

## Options
1. PSI
2. p-value

## Behavior

The user can select only one metric type at a time.

### Example
If user selects:
- PSI

Then all selected feature lines should display PSI values.

If user selects:
- p-value

Then all selected feature lines should display p-values.

---

# Control 2 — Feature Selection

## Type
Multi-select dropdown

## Maximum Selection
3 features maximum

## Example Features
- age
- education
- sex
- income
- balance

---

# Dynamic Chart Behavior

## Example Scenario

If the user selects:

### Metric Type
PSI

### Features
- age
- education
- sex

Then:
- 3 overlapping line charts should be displayed
- Each line represents one selected feature
- All lines should be plotted across batches

---

# Dynamic Chart Axes

## X-Axis
Batch Number

## Y-Axis
Selected Metric Value

### Depending on User Selection
- PSI values
OR
- p-values

---

# Dynamic Chart Visualization

## Chart Type
Overlapping multi-line chart

## Requirements
- Different colored lines for each feature
- Interactive hover tooltips
- Legend for feature names
- Smooth line rendering
- Responsive resizing

---

# Dynamic Chart Example

--------------------------------------------------------------
| Metric: [ PSI ▼ ]                                          |
| Features: [ age ] [ education ] [ sex ]                    |
--------------------------------------------------------------
|                                                            |
|                 Overlapping Line Chart                     |
|                                                            |
|   age        ─────────────                                 |
|   education  ─────────────                                 |
|   sex        ─────────────                                 |
|                                                            |
| X-Axis → Batch                                             |
| Y-Axis → PSI                                               |
--------------------------------------------------------------

---

# Layout Recommendations

- Maintain equal chart heights
- Keep consistent spacing between charts
- Use responsive chart containers
- Add subtle borders or cards around charts
- Use modern enterprise monitoring aesthetics

---

# UI Design Recommendations

## Theme
- Dark theme
- Professional monitoring appearance

## Chart Style
- Smooth line charts
- Minimal clutter
- Clear axis labels
- Proper legends

## Colors
- Blue → Data Drift
- Orange → Prediction Drift
- Green → Model Performance
- Multi-color → Dynamic Feature Lines

---

# Interaction Requirements

- All charts should be interactive
- Enable zoom and hover support
- Charts should resize responsively
- Dynamic chart should update instantly on selection changes

---

# Important Notes

- The Dynamic Feature Drift Chart is the most important exploratory chart
- Limit feature selection to 3 for readability
- Keep the layout balanced and visually clean
- Ensure all 4 charts have consistent dimensions
- Avoid overcrowding charts with excessive legends or annotations

# Section 3 — Feature Importance Analysis

## Section Behavior

The Feature Importance Analysis section should remain collapsible and expandable.

This section is used to explain:
- Total available features
- Important selected features
- Dropped features after analysis
- Feature importance statistics

The section should remain simple, clean, and table-focused.

---

# Overall Layout Structure

--------------------------------------------------------------
|               Feature Importance Analysis                  |
--------------------------------------------------------------
|                                                            |
| Total Features | Important Features | Low Importance Features |
|       15       |         12         |         3             |
|                                                            |
--------------------------------------------------------------
|                                                            |
|                 Feature Importance Table                   |
|                                                            |
--------------------------------------------------------------

---

# Top Metrics Row

The top area should contain 3 metric cards displayed horizontally.

All cards should have:
- Equal width
- Equal spacing
- Large centered values
- Clean card styling

---

# Metric 1 — Total Features

## Purpose
Displays the total number of features available in the reference dataset.

## Example Value
15

---

# Metric 2 — Important Features

## Purpose
Displays the number of features selected as important after feature importance analysis.

## Example Value
12

---

# Metric 3 — Low Importance Features

## Purpose
Displays the number of features with mean permutation importance below 0.001. These features remain in the model and inputs.

## Example Value
3

---

# Feature Importance Table

Below the metric cards, display a detailed feature importance table.

The table should occupy full width.

---

# Table Columns

## Column 1 — Feature
Displays feature name.

### Example
- Age
- Education
- Income
- Sex

---

## Column 2 — Importance Mean

Displays average feature importance score.

### Example
0.584

---

## Column 3 — Importance Std

Displays standard deviation of feature importance.

### Example
0.00214

---

## Column 4 — Low Importance

Displays whether the feature's mean permutation importance is below 0.001.

### Values
- True
- False

---

# Table Layout Example

--------------------------------------------------------------
| Feature | Importance Mean | Importance Std | Low Importance |
--------------------------------------------------------------
| Age     | 0.584           | 0.00214        | False         |
| Income  | 0.121           | 0.00091        | False         |
| Balance | 0.0002          | 0.00010        | True          |
--------------------------------------------------------------

---

# Table Design Requirements

- Full-width responsive table
- Scrollable if feature count is large
- Dark theme compatible
- Proper row spacing
- Highlight important features visually
- Use clean column alignment

---

# UI Styling Recommendations

## Theme
- Modern dark enterprise theme

## Design Style
- Minimalistic
- Analytics-focused
- Clean table layout

## Suggested Colors
- Blue → Important features
- Red/Orange → Low importance features
- Neutral dark background

---

# Layout Recommendations

- Keep the metric cards compact
- Maintain proper spacing between metrics and table
- Ensure table readability
- Avoid unnecessary visual clutter

---

# Important Notes

- This section should remain simple and informative
- Focus should primarily be on the feature importance table
- Avoid adding unnecessary charts in this section
- Keep the layout lightweight and clean

# Section 4 — Batch Metrics

## Section Behavior

The Batch Metrics section should remain collapsible and expandable.

This section is the primary detailed monitoring and analytics section of the dashboard.

The purpose of this section is to display:
- Current batch monitoring information
- Data drift analysis
- Feature-level drift statistics
- Feature distribution comparison
- Prediction drift analysis

The layout should remain modular, vertically structured, and visually separated into subsections.

---

# Overall Layout Structure

--------------------------------------------------------------
|                     Batch Metrics                          |
--------------------------------------------------------------

| Batch Information & Overall Stats                          |

--------------------------------------------------------------

| Data Drift Section                                         |
|  - Drift Stats Card                                        |
|  - Feature vs PSI Bar Chart                                |
|  - Feature Details Table                                   |
|  - Feature Distribution Analysis                           |

--------------------------------------------------------------

| Prediction Drift Section                                   |
|  - Prediction Drift Stats Card                             |
|  - Prediction Distribution Analysis                        |

--------------------------------------------------------------

---

# Section 4.1 — Batch Information

This section appears at the top of the Batch Metrics block.

---

# Batch Header

Display:
- Batch Number
- Timestamp

## Example
Batch-15 | 2026-05-19 14:30:00

---

# Overall Stats Card

Below the batch header, display one horizontal stats card.

---

# Overall Stats Card Layout

--------------------------------------------------------------
| Status | Action | Retraining Done | Accuracy Shift | Model Promotion Status |
--------------------------------------------------------------

---

# Overall Stats Fields

## Status
Displays overall monitoring severity.

### Example Values
- Healthy
- Warning
- Severe

---

## Action
Displays triggered system action.

### Example Values
- None
- Trigger Retraining
- Alert Generated

---

## Retraining Done
Displays whether retraining occurred.

### Example Values
- Yes
- No

---

## Accuracy Shift
Displays model accuracy shift after monitoring.

### Example
+0.0014

---

## Model Promotion Status

Displays whether the retrained model was promoted to production.

### Example Values
- Promoted
- Not Promoted

---

# UI Styling

## Status Colors
- Green → Healthy
- Orange → Warning
- Red → Severe

---

# Section 4.2 — Data Drift

This section focuses entirely on input feature drift analysis.

---

# Data Drift Stats Card

Display a compact stats card.

---

# Data Drift Stats Layout

--------------------------------------------------------------
| Status | Overall Drift Score | Drifted Features            |
--------------------------------------------------------------

---

# Data Drift Stats Fields

## Status
Current data drift severity.

### Example
Severe

---

## Overall Drift Score
Combined overall drift score.

### Example
0.5904

---

## Drifted Features
Number of drifted features along with drift percentage.

### Example
6 / 14 (42.8%)

---

# Section 4.3 — Feature vs PSI Chart

Below the Data Drift Stats Card, display a horizontal bar chart.

---

# Chart Purpose

Displays feature-wise PSI drift severity.

---

# Chart Type

Horizontal Bar Chart

---

# Axes

## Y-Axis
Feature Names

### Example
- Age
- Income
- Balance

---

## X-Axis
PSI Value

---

# Bar Coloring Logic

## Green
Feature stable

### Example
PSI < 0.1

---

## Orange
Warning-level drift

### Example
0.1 <= PSI < 0.2

---

## Red
Severe drift

### Example
PSI >= 0.2

---

# Visualization Requirements

- Sort bars by PSI descending
- Highest drift feature appears at top
- Interactive hover tooltip
- Responsive chart width

---

# Section 4.4 — Feature Details Table

Below the PSI chart, display a detailed feature drift table.

This table is one of the most important analysis tables in the dashboard.

---

# Table Requirements

The table should be:
- Sortable
- Filterable
- Scrollable
- Full-width

---

# Table Columns

## Feature
Feature name

---

## Type
Feature type

### Values
- Numerical
- Categorical

---

## PSI
PSI score

---

## KS / Chi p-value
- KS p-value for numerical features
- Chi-Square p-value for categorical features

---

## Reference Mean
Reference dataset mean

### Important Rule
For categorical features, this field should remain blank.

---

## Current Mean
Current batch mean

### Important Rule
For categorical features, this field should remain blank.

---

## Mean Shift
Show both the signed difference (current mean minus reference mean) and the percentage change relative to the absolute reference mean. Show N/A for percentage when the reference mean has magnitude below 1e-9.

### Important Rule
For categorical features, this field should remain blank.

---

## Drift Status

Displays whether the feature drifted or not.

### Allowed Values
- Drifted
- Not Drifted

---

# Table Filtering

## Filter Options
- Filter by feature type
- Filter by drift status

---

# Table Sorting

## Sort Options
- Sort by PSI
- Sort by p-value

---
# Section 4.5 — Feature Distribution Analysis

## Section Purpose

This section is used to visually compare:
- Reference dataset distribution
- Current batch distribution

The visualization and side information cards should dynamically change based on the selected feature type.

---

# Feature Selection

At the top of this section, provide a dropdown.

## Dropdown Behavior

The dropdown allows the user to select a feature.

---

# Default Selection

By default:
- Automatically select the highest drifted feature

---

# Feature Type Detection

The visualization should dynamically adapt based on whether the selected feature is:
- Numerical
- Categorical

---

# Numerical Feature Visualization

If the selected feature is numerical:

## Main Chart
Display overlapping KDE distribution curves.

---

# KDE Chart Purpose

Compare:
- Reference distribution
- Current batch distribution

---

# KDE Visualization Requirements

- Two overlapping smooth KDE curves
- Clear legend
- Interactive hover support
- Responsive layout

---

# Right Side Information Cards (Numerical Features)

For numerical features, the right side must contain 2 stacked information cards.

---

# Card 1 — Summary Statistics

Display:
- Mean
- Median
- Standard Deviation
- Minimum
- Maximum

---

# Card 2 — Drift Statistics

Display:
- PSI
- p-value
- Drift Status
- Mean Shift
- Distribution Shift

---

# Numerical Layout Structure

--------------------------------------------------------------
| KDE Distribution Chart | Summary Statistics Card           |
|                         |---------------------------------- |
|                         | Drift Statistics Card            |
--------------------------------------------------------------

---

# Categorical Feature Visualization

If the selected feature is categorical:

## Main Chart
Display stacked bar comparison chart.

---

# Stacked Bar Purpose

Compare category percentages between:
- Reference dataset
- Current batch

---

# Visualization Layout

Two stacked horizontal bars:

## Bar 1
Reference Distribution

## Bar 2
Current Distribution

Each segment represents a category percentage.

---

# Right Side Information Cards (Categorical Features)

For categorical features, display only ONE card on the right side.

No summary statistics card should be shown.

---

# Card — Drift Statistics

Display:
- PSI
- Chi-Square p-value
- Drift Status
- Distribution Shift

---

# Categorical Layout Structure

--------------------------------------------------------------
| Stacked Distribution Chart | Drift Statistics Card         |
--------------------------------------------------------------

---

# Category Drift Summary Table

Below the stacked chart, display a concise category summary table.

---

# Table Columns

## Category
Category name

---

## Reference %
Reference dataset percentage

---

## Current %
Current batch percentage

---

## Change %
Percentage difference between distributions

---

# Change Coloring

## Positive Change
Green

## Negative Change
Red

---

# Important UI Behavior

## Numerical Features
- Show 2 right-side cards
- Show KDE overlapping chart

## Categorical Features
- Show only 1 right-side card
- Show stacked bar chart

The entire layout should dynamically update when the selected feature changes.

# Section 4.6 — Prediction Drift

This section focuses on prediction/target drift analysis.

The layout should visually resemble the Feature Distribution Analysis section.

---

# Prediction Drift Stats Card

Display:
- Status
- Overall Drift Score
- p-value

---

# Example Layout

--------------------------------------------------------------
| Status | Overall Drift Score | p-value                     |
--------------------------------------------------------------

---

# Prediction Distribution Analysis

The Prediction Distribution Analysis block should have the same layout and visualization behavior as the Feature Distribution Analysis section.

The only difference is:

- The target feature should already be selected by default
- User does not need to manually select the target feature

---

# Numerical Target

If target is numerical:
- Show overlapping KDE distribution curves

---

# Categorical Target

If target is categorical:
- Show stacked bar comparison chart

---

# Purpose

Compare:
- Reference target distribution
- Current prediction distribution

---

# UI Design Recommendations

## Theme
- Modern dark analytics dashboard

---

# Layout Style
- Modular card-based structure
- Proper vertical spacing
- Responsive containers

---

# Chart Requirements

All charts should:
- Be interactive
- Support hover tooltips
- Resize responsively
- Maintain consistent dark styling

---

# Important Design Notes

- This is the largest and most detailed section
- Maintain clear separation between subsections
- Keep tables readable
- Avoid overcrowding
- Ensure feature analysis remains easy to interpret
- Feature Distribution Analysis should dynamically adapt to feature type
- Use strong visual indicators for severe drift

# Section 5 — History

## Section Behavior

The History section should remain collapsible and expandable.

This section is used to display all monitoring events generated during monitoring.

The section should mainly contain:
- A scrollable monitoring events table
- Clickable event rows
- Batch navigation functionality

---

# Overall Layout Structure

--------------------------------------------------------------
|                         History                            |
--------------------------------------------------------------

|                Monitoring Events Table                     |

--------------------------------------------------------------

---

# Monitoring Events Table

The History section should contain a single scrollable events table.

Each row in the table represents one monitoring event.

The table should follow an event-log style format.

---

# Table Row Format

Each row should contain:
- Timestamp
- Drift Severity
- Batch ID
- Drift Summary
- Global PSI
- Action Taken
- Model Decision

---

# Example Table Rows

🔴 2026-05-18 13:13:18 - CRITICAL DRIFT DETECTED  
Batch 15 | 6 features drifted | Global PSI: 0.59  
Action: Retraining Triggered  
Model Status: Not Promoted

---

🟡 2026-05-18 13:10:45 - WARNING  
Batch 12 | 2 features drifted | Global PSI: 0.18  
Action: Monitoring Continued  
Model Status: No Action

---

🟢 2026-05-18 13:08:12 - HEALTHY  
Batch 10 | No Drift Detected | Global PSI: 0.05  
Action: Monitoring Continued  
Model Status: Stable

---

# Row Design

Each row should visually appear like:
- Monitoring log entry
- Alert/event feed
- Expandable card-style row

---

# Status Color Mapping

## Critical Drift
🔴 Red

---

## Warning
🟡 Orange/Yellow

---

## Healthy
🟢 Green

---

# Row Click Behavior

Every event row should be clickable.

---

# On Clicking a Row

When a user clicks a row:

## Required Actions

### 1. Navigate Automatically
Automatically navigate/scroll to the Batch Metrics section.

---

### 2. Load Selected Batch Analytics
Load the selected batch's detailed information inside Batch Metrics.

---

### 3. Update Entire Batch Metrics Section

The following components must refresh dynamically:

- Batch Header
- Overall Stats Card
- Data Drift Stats
- Feature vs PSI Chart
- Feature Details Table
- Feature Distribution Analysis
- Prediction Drift Analysis

All analytics should update using the selected batch.

---

# Selected Row Behavior

When a row is selected:
- Highlight the row visually
- Keep the selected batch active until another row is clicked

---

# Table Requirements

The table should be:
- Scrollable
- Interactive
- Responsive
- Dark-theme compatible
- Readable for large monitoring history

---

# Layout Recommendations

- Use compact row spacing
- Keep event details readable
- Maintain proper vertical spacing between rows
- Allow large event history scrolling

---

# Important Notes

- This section acts as the monitoring event log
- Every row represents a complete monitoring event summary
- The table should strongly integrate with Batch Metrics
- Clicking a row should immediately open the corresponding batch analysis
