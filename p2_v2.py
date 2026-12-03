from pathlib import Path
import numpy as np
import pandas as pd
import streamlit as st
import plotly.express as px
import matplotlib.pyplot as plt


st.set_page_config(page_title="Citi Bike Redistribution Dashboard", layout="wide")
st.title("Citi Bike Analytics Dashboard")
st.markdown("""The goal of our dashboard is to provide information, data, and solutions to Citi Bike’s bike flow problem. The bike flow problem is that Citi Bike, a bike rental service, does not have even flow to its stations. In New York City, where our data is sourced from, bikes are ridden in the morning to popular locations that feature transit connections, office spaces, retail, and other attractions. In the evenings, the bikes are not taken back to their original locations, leaving a surplus of bikes in certain stations and a deprivation of bikes in others.
With these visualizations, we will show which stations are “problem areas” - areas that have a significant surplus or deprivation by the end of the day - and provide solutions as to how Citi Bike can incentivize customers to ride bikes to residential areas in the evenings."""
)
st.sidebar.header("Shared data settings")

local_path = Path(__file__).resolve().parent / "citibike_cleanedfile.parquet"

csv_path = st.sidebar.text_input(
    "Data file path", str(local_path)
)

uploaded = st.sidebar.file_uploader(
    "Or upload a data file",
    type=["csv", "parquet"]
)

# Centralized master trip data: only columns used by the dashboard.
REQUIRED = ["Started At", "Ended At", "Start Station Name", "End Station Name", "Member Casual", "Rideable Type"]

@st.cache_data(show_spinner="Loading trips...", max_entries=1)
def load_data(source):
   filename = getattr(source, "name", str(source))
   if filename.lower().endswith(".parquet"):
       try:
           df = pd.read_parquet(source, columns=REQUIRED)
       except Exception:
           if hasattr(source, "seek"):
               source.seek(0)
           df = pd.read_parquet(source)
   else:
       df = pd.read_csv(source, usecols=lambda c: c.strip() in REQUIRED, low_memory=False)
   df.columns = df.columns.str.strip()
   missing = [c for c in REQUIRED if c not in df.columns]
   if missing:
       raise ValueError("Missing columns: " + ", ".join(missing))
   df = df[REQUIRED]
   for c in REQUIRED[:2]:
       df[c] = pd.to_datetime(df[c], errors="coerce")
   for c in REQUIRED[2:]:
       df[c] = df[c].astype("string").str.strip()
   df["Member Casual"] = df["Member Casual"].str.lower()
   df["Rideable Type"] = df["Rideable Type"].str.lower().str.replace("_", " ", regex=False)
   original_count = len(df)
   df = df.loc[df["Started At"].notna() & df["Ended At"].notna() & (df["Ended At"] >= df["Started At"])].copy()
   for c in REQUIRED[2:]:
       df[c] = df[c].astype("category")
   for prefix, col in [("start", "Started At"), ("end", "Ended At")]:
       df[prefix + "_date"] = df[col].dt.normalize()
       df[prefix + "_hour"] = df[col].dt.hour.astype("int8")
   df["billed_min"] = np.ceil((df["Ended At"] - df["Started At"]).dt.total_seconds() / 60)
   df["ebike"] = df["Rideable Type"].isin(["electric bike", "ebike", "e-bike"])
   return df, original_count

try:
   df, original_count = load_data(uploaded if uploaded is not None else csv_path)
except (OSError, ValueError, pd.errors.ParserError) as exc:
   st.error(f"Unable to load data: {exc}")
   st.stop()
if df.empty:
   st.error("No valid trips found.")
   st.stop()
st.caption(f"{len(df):,} valid trips loaded; {original_count-len(df):,} invalid-time trips excluded.")


st.sidebar.subheader("Pricing assumptions (2026 NYC)")
MEMBERSHIP = st.sidebar.number_input("Annual membership ($)", min_value=0.0, value=239.0)
UNLOCK = st.sidebar.number_input("Non-member unlock fee ($)", min_value=0.0, value=4.99)
NONMEMBER_MIN = st.sidebar.number_input("Non-member $/min (e-bike & overage)", min_value=0.0, value=0.41)
MEMBER_MIN = st.sidebar.number_input("Member $/min (e-bike & overage)", min_value=0.0, value=0.27)
NONMEMBER_INCLUDED = 30   # classic minutes included in a single ride
MEMBER_INCLUDED = 45      # classic minutes included for members




PEAK_HOURS = [6, 7, 8, 9, 16, 17, 18, 19]


@st.cache_data(max_entries=1)
def benchmark_medians(daily_flow, date_strings):
   all_dates = pd.to_datetime(list(date_strings))
   stations = sorted(daily_flow["station"].dropna().unique())
   pieces = []
   for offset in range(0, len(stations), 20):
       batch = stations[offset:offset+20]
       index = pd.MultiIndex.from_product([all_dates, range(24), batch], names=["date", "hour_of_day", "station"])
       data = daily_flow[daily_flow["station"].isin(batch)].set_index(["date", "hour_of_day", "station"])["flow"].reindex(index, fill_value=0).rename("net_flow").reset_index()
       data["weekday"] = data["date"].dt.day_name()
       pieces.append(data.groupby(["station", "weekday", "hour_of_day"], as_index=False)["net_flow"].median())
   return pd.concat(pieces, ignore_index=True)




def render_hourly(df):
   # Create Line Graph of Net Bike Flow
   st.divider()
   st.subheader("Hourly Net Bike Flow Graph")


   activity = shared_activity(df)
   daily_flow = activity.dropna(subset=["station"])[["date", "hour_of_day", "station", "flow"]]

   stations = sorted(daily_flow["station"].dropna().unique())
   if not stations:
       st.info("No named stations available.")
       return
   selected_station = st.selectbox("Select a station", stations, key="hourly_station")


   all_dates = pd.date_range(
       start=pd.Timestamp(start_date),
       end=max(pd.Timestamp(end_date), df["Ended At"].max().normalize()),
       freq="D",
   )
   complete_index = pd.MultiIndex.from_product(
       [all_dates, range(24)], names=["date", "hour_of_day"]
   )
   station_daily_flow = (
       daily_flow[daily_flow["station"] == selected_station]
       .set_index(["date", "hour_of_day"])["flow"]
       .reindex(complete_index, fill_value=0)
       .rename("net_flow")
       .reset_index()
   )
   station_daily_flow["weekday"] = station_daily_flow["date"].dt.day_name()


   weekday_order = [
       "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"
   ]
   average_flow = (
       station_daily_flow.groupby(["weekday", "hour_of_day"], as_index=False)["net_flow"]
       .mean()


   )


   median_flow = (
       station_daily_flow.groupby(
           ["weekday", "hour_of_day"], as_index=False, observed=True
       )["net_flow"]
       .median()
   )


   average_flow["weekday"] = pd.Categorical(
       average_flow["weekday"], categories=weekday_order, ordered=True
   )


   station_medians = benchmark_medians(daily_flow, tuple(all_dates.strftime("%Y-%m-%d")))


   all_station_median = (
       station_medians.groupby(
           ["weekday", "hour_of_day"], as_index=False, observed=True
       )["net_flow"]
       .median()
       .rename(columns={"net_flow": "all_station_median"})
   )
   comparison = median_flow.merge(
       all_station_median, on=["weekday", "hour_of_day"]
   )
   selected_median = comparison["net_flow"].median()
   benchmark_median = comparison["all_station_median"].median()
   median_difference = selected_median - benchmark_median


   largest_loss = average_flow.loc[average_flow["net_flow"].idxmin()]
   largest_gain = average_flow.loc[average_flow["net_flow"].idxmax()]




   loss_col, gain_col, comp_col = st.columns(3)
   loss_col.metric(
       "Largest average net loss",
       f'{largest_loss["net_flow"]:.2f} bikes/hour',
       f'{largest_loss["weekday"]}, {int(largest_loss["hour_of_day"]):02d}:00',
   )
   gain_col.metric(
       "Largest average net gain",
       f'{largest_gain["net_flow"]:.2f} bikes/hour',
       f'{largest_gain["weekday"]}, {int(largest_gain["hour_of_day"]):02d}:00',
   )
   comp_col.metric(
       "Selected station median flow",
       f"{selected_median:.2f} bikes/hour",
       f"{median_difference:+.2f} vs all-station median",
   )
   st.caption(
       "These are potential rebalancing hotspots based on ride flow, not current bike inventory."
   )


   daily_rider_counts = (
       df.loc[df["Start Station Name"] == selected_station]
       .groupby(["start_date", "Member Casual"], observed=True)
       .size().unstack(fill_value=0)
       .reindex(index=pd.date_range(start_date, end_date), columns=["casual", "member"], fill_value=0)
   )


   avg_col, member_col = st.columns(2)
   avg_col.metric("Avg. casual rides per day", f'{daily_rider_counts["casual"].mean():.1f}')
   member_col.metric("Avg. member rides per day", f'{daily_rider_counts["member"].mean():.1f}')
   average_flow = average_flow.sort_values(["weekday", "hour_of_day"])
   fig = px.line(
       average_flow,
       x="hour_of_day",
       y="net_flow",
       color="weekday",
       category_orders={"weekday": weekday_order},
       markers=True,
   )


   fig.add_hline(y=2.5, line_dash="dash", line_color="gray")
   fig.update_layout(
       xaxis_title="Hour of day",
       yaxis_title="Average net bikes (arrivals − departures)",
   )


   st.plotly_chart(fig, width="stretch", key="hourly_flow_chart")




def add_costs(df, unlock, nm_min, m_min):
  """What each ride costs a casual rider vs. the same ride as a member."""
  df = df.copy()
  df["cost_casual"] = np.where(
      df["ebike"],
      unlock + nm_min * df["billed_min"],
      unlock + nm_min * np.maximum(0, df["billed_min"] - NONMEMBER_INCLUDED),
  )
  df["cost_member"] = np.where(
      df["ebike"],
      m_min * df["billed_min"],
      m_min * np.maximum(0, df["billed_min"] - MEMBER_INCLUDED),
  )
  df["saving"] = df["cost_casual"] - df["cost_member"]
  return df


def render_membership(df):
   trips = df
   casual = add_costs(trips.loc[trips["Member Casual"] == "casual", ["Start Station Name", "End Station Name", "ebike", "billed_min"]], UNLOCK, NONMEMBER_MIN, MEMBER_MIN)
   n_days = trips["start_date"].nunique()




   # ------------------------------------------------------------------ header + KPIs
   st.title("🚲 Casual → Member: Who Should Convert?")
   st.caption(
      f"{len(trips):,} rides over {n_days} days "
      f"({trips['start_date'].min().date()} to {trips['start_date'].max().date()})."
   )




   # Pie chart for casual vs. members
   st.subheader("Rider Distribution")
   rider_counts = trips["Member Casual"].value_counts().reindex(["casual", "member"], fill_value=0)
   if rider_counts.sum() == 0:
       st.info("No recognized rider types.")
       return
   fig, ax = plt.subplots()
   ax.pie(
      rider_counts,
      labels=["Casual", "Member"],
      autopct="%.1f%%",
      startangle=90,
      colors=["#ff9999", "#66b3ff"]
   )
   ax.axis("equal")
   st.pyplot(fig)
   plt.close(fig)




   # ------------------------------------------------------------------ 2. savings
   st.header("2 · What membership would save them")
   left, right = st.columns(2)




   with left:
      st.subheader("Savings calculator")
      rides_per_week = st.slider("Rides per week", 1, 20, 5)
      ebike_pct = st.slider("E-bike share of rides (%)", 0, 100, int(round(casual["ebike"].mean() * 100)) if not casual.empty else 0)
      avg_min = st.slider("Average ride (minutes)", 3, 45, 14)




      e = ebike_pct / 100
      cost_casual_ride = (e * (UNLOCK + NONMEMBER_MIN * avg_min)
                          + (1 - e) * (UNLOCK + NONMEMBER_MIN * max(0, avg_min - NONMEMBER_INCLUDED)))
      cost_member_ride = (e * MEMBER_MIN * avg_min
                          + (1 - e) * MEMBER_MIN * max(0, avg_min - MEMBER_INCLUDED))
      rides_per_year = rides_per_week * 52
      casual_year = cost_casual_ride * rides_per_year
      member_year = MEMBERSHIP + cost_member_ride * rides_per_year




      m1, m2, m3 = st.columns(3)
      m1.metric("Casual / year", f"${casual_year:,.0f}")
      m2.metric("Member / year", f"${member_year:,.0f}")
      m3.metric("Saves / year", f"${casual_year - member_year:,.0f}")




      per_ride_gain = cost_casual_ride - cost_member_ride
      if per_ride_gain > 0:
          be = int(np.ceil(MEMBERSHIP / per_ride_gain))
          st.info(f"Break-even ≈ {be} rides/year ({be / 52:.1f} per week).")




   with right:
      st.subheader("Average cost per ride")
      st.caption("Modelled across all casual rides in the data.")
      cost_compare = casual.groupby("ebike", observed=True)[["cost_casual", "cost_member"]].mean()
      cost_compare = cost_compare.reindex([False, True])
      cost_compare.index = ["Classic", "E-bike"]
      cost_compare.columns = ["Casual pays", "Member pays"]
      st.bar_chart(cost_compare, y_label="$ per ride")
      st.caption(
          "Model ignores day passes, Manhattan e-bike fee caps and the 60 free e-bike "
          "minutes members get, so real savings may be a bit lower."
      )




   # ------------------------------------------------------------------ Top Stations to Target
   st.subheader("Top Stations to Target")




   # Calculate the top start and end stations for casual riders
   top_start_stations = casual["Start Station Name"].astype("string").value_counts().head(10)
   top_end_stations = casual["End Station Name"].astype("string").value_counts().head(10)




   # Display the top start stations
   left, right = st.columns(2)
   with left:
      st.caption("Top 10 Start Stations for Casual Riders")
      st.table(top_start_stations.rename_axis("Station").reset_index(name="Rides"))




   # Display the top end stations
   with right:
      st.caption("Top 10 End Stations for Casual Riders")
      st.table(top_end_stations.rename_axis("Station").reset_index(name="Rides"))




def render_station_flow(df):
   st.subheader("Citi Bike Station Flow Analysis")
   start_col = next((c for c in ("Start Station Name", "start_station_name") if c in df.columns), None)
   end_col = next((c for c in ("End Station Name", "end_station_name") if c in df.columns), None)
   if start_col is None or end_col is None:
       st.error("Missing start or end station name column.")
       return
   if df.empty:
       st.info("No rides match the shared filters.")
       return
   # Count departures and arrivals for each station.
   activity = shared_activity(df).dropna(subset=["station"])
   station_flow = activity.groupby("station", sort=True)[["Pickups", "Drop-offs"]].sum().rename(columns={"Pickups": "departures", "Drop-offs": "arrivals"})
   # Original value_counts ordering determines ties in top-ten lists.
   departures_order = df[start_col].cat.remove_unused_categories().astype("string").value_counts().index
   arrivals_order = df[end_col].cat.remove_unused_categories().astype("string").value_counts().index
   station_flow = station_flow.reindex(departures_order.union(arrivals_order, sort=False))
   station_flow.index.name = None
   station_flow['net_flow'] = station_flow['arrivals'] - station_flow['departures']
   # Calculate flow metrics and rank stations.
   station_flow['abs_net_flow'] = station_flow['net_flow'].abs()
   station_flow['flow_direction'] = station_flow['net_flow'].apply(lambda x: 'Positive' if x > 0 else 'Negative' if x < 0 else 'Neutral')
   value_counts = station_flow['flow_direction'].value_counts()
   station_flow['total_activity'] = station_flow['departures'] + station_flow['arrivals']
   sorted_stations = station_flow.sort_values(by='abs_net_flow', ascending=False).head(10)
   balanced_stations = station_flow[station_flow['total_activity']>=100].sort_values(by='abs_net_flow', ascending=True).head(10)
   busiest_stations = station_flow.sort_values(by='total_activity', ascending=False).head(10)
   least_busy_stations = station_flow.sort_values(by='total_activity', ascending=True).head(10)
   # Switch between station flow views.
   selected_view = st.selectbox('choose station view', ['All Stations', 'Top ten most imbalanced','Top ten most balanced', 'Busiest', 'Least Busy'], key='freddy_station_flow_view')
   if selected_view == 'All Stations':
       plot_df = station_flow
   elif selected_view == 'Top ten most imbalanced':
       plot_df = sorted_stations
   elif selected_view == 'Top ten most balanced':
       plot_df = balanced_stations
   elif selected_view == 'Busiest':
       plot_df = busiest_stations
   else:
       plot_df = least_busy_stations
   if plot_df.empty:
       st.info("No stations match this view.")
       return
   # Create a scatter plot to visualize departures and arrivals for each station
   fig = px.scatter(
       plot_df,
       x='departures',
       y='arrivals',
       title='Citi Bike Station Departures vs. Arrivals',
       labels={'departures': 'Departures', 'arrivals': 'Arrivals'},
       color='flow_direction',
       size='total_activity',
       color_discrete_map={'Positive': 'green', 'Negative': 'red', 'Neutral': 'blue'},
       hover_name= plot_df.index,hover_data= ['departures', 'arrivals', 'net_flow', 'total_activity']
   )
   # Add a reference line where arrivals equal departures.
   flow_max = max(1, plot_df[['departures', 'arrivals']].to_numpy().max())
   fig.add_shape(
       type='line',
       x0=0,
       y0=0,
       x1=flow_max,
       y1=flow_max,
       line={'color': 'gray', 'dash': 'dash'},
   )
   fig.update_xaxes(range=[0, max(1, plot_df['departures'].max()) * 1.1])
   fig.update_yaxes(range=[ -max(1, plot_df['arrivals'].max())*0.05,max(1, plot_df['arrivals'].max()) * 1.1])
   # Display stacked bars for the busiest and least busy stations.
   if selected_view in ['Busiest', 'Least Busy']:
       fig = px.bar(
           plot_df,
           x=['departures', 'arrivals'],
           y=plot_df.index,
           orientation='h',
           barmode='stack',
           title=f'Citi Bike Station Departures and Arrivals - {selected_view}',
           labels={'value': 'Count', 'variable': 'Flow Type'},
           color_discrete_map={'departures': 'red', 'arrivals': 'green'},
           hover_data=['net_flow', 'total_activity']


       )
       fig.update_yaxes(autorange='reversed')
       fig.update_layout(xaxis_title='Total Activity', yaxis_title='Station Name', legend_title='Station Activity')
   st.plotly_chart(fig, key="freddy_station_flow_chart")
   st.subheader("Station Performance Details")
   st.dataframe(plot_df.reset_index().rename(columns={"index": "Station"}))


# Heatamap Visualization
# COLUMN MAPPING

START_TIME_COL = "Started At"
END_TIME_COL = "Ended At"
START_STATION_COL = "Start Station Name"
END_STATION_COL = "End Station Name"


# Shared daily station activity, used by all three flow visualizations.
# Missing station names are retained here for the all-stations heatmap only.
@st.cache_data(max_entries=1, show_spinner="Aggregating station activity...")
def build_daily_activity(df):
    def counts(prefix, station, name):
        return (df.groupby([prefix + "_date", prefix + "_hour", station], observed=True, dropna=False)
                .size().rename(name).reset_index()
                .rename(columns={prefix + "_date": "date", prefix + "_hour": "hour_of_day", station: "station"}))
    pickups = counts("start", START_STATION_COL, "Pickups")
    dropoffs = counts("end", END_STATION_COL, "Drop-offs")
    # Different start/end category dictionaries must be normalized before merging.
    for frame in (pickups, dropoffs):
        frame["station"] = frame["station"].astype("string")
    activity = pickups.merge(dropoffs, on=["date", "hour_of_day", "station"], how="outer")
    for c in ("Pickups", "Drop-offs"):
        activity[c] = activity[c].fillna(0).astype("int64")
    activity["flow"] = activity["Drop-offs"] - activity["Pickups"]
    return activity

# One reference per script run, so All Visualizations does not deserialize repeatedly.
_daily_activity = None
def shared_activity(df):
    global _daily_activity
    if _daily_activity is None:
        _daily_activity = build_daily_activity(df)
    return _daily_activity


def build_station_activity(daily_activity):
    activity = daily_activity.dropna(subset=["station"])[["station", "date", "hour_of_day", "Pickups", "Drop-offs"]].copy()
    activity["Day"] = activity["date"].dt.day_name()
    activity = (activity.groupby(["station", "Day", "hour_of_day"], as_index=False)[["Pickups", "Drop-offs"]].sum()
                .rename(columns={"station": "Station", "hour_of_day": "Hour"}))

    activity["Net Flow"] = (
        activity["Drop-offs"] - activity["Pickups"]
    )

    activity["Total Activity"] = (
        activity["Drop-offs"] + activity["Pickups"]
    )

    activity["Imbalance (%)"] = (
        activity["Net Flow"]
        / activity["Total Activity"].where(
            activity["Total Activity"] >= 10
        )
    ) * 100

    return activity


# MAIN HEATMAP FUNCTION

def render_heatmap(df):

    daily_activity = shared_activity(df)
    station_activity = build_station_activity(daily_activity)

    days_order = [
        "Monday", "Tuesday", "Wednesday",
        "Thursday", "Friday", "Saturday", "Sunday"
    ]

    st.subheader("Hourly Station Activity Heatmap by Day of Week")

    # INTERACTIVE ENHANCEMENTS

    col1, col2, col3 = st.columns([2, 2, 1])

    with col1:

        station_options = ["All Stations"] + sorted(station_activity["Station"].unique())

        chosen_station = st.selectbox(
            "Select Station",
            station_options,
            key="heat_station"
        )

    with col2:

        metric_mode = st.radio(
            "Station Activity",
            [
                "Net Flow (Drop-offs - Pickups)",
                "Pickups Only (Outflow)",
                "Drop-offs Only (Inflow)",
                "Imbalance Percentage"
            ],
            horizontal=True,
            key="heat_metric"
        )

    with col3:

        show_values = st.checkbox(
            "Show Cell Values",
            value=False,
            key="heat_text"
        )

    # Reuse station aggregates; retain unnamed trips in the all-stations totals.
    if chosen_station == "All Stations":
        totals = daily_activity.groupby(["date", "hour_of_day"], as_index=False)[["Pickups", "Drop-offs"]].sum()
        totals["Day"] = totals["date"].dt.day_name()
        totals = totals.groupby(["Day", "hour_of_day"], as_index=False)[["Pickups", "Drop-offs"]].sum().rename(columns={"hour_of_day": "Hour"})
    else:
        totals = station_activity.loc[station_activity["Station"] == chosen_station]
    def grid(metric):
        return (totals.pivot(index="Day", columns="Hour", values=metric)
                .reindex(index=days_order, columns=range(24)).fillna(0))
    p_grid = grid("Pickups")
    d_grid = grid("Drop-offs")

    # DYNAMIC METRIC AND COLOR SELECTION

    color_range = None
    value_format = ",.0f"

    if metric_mode == "Net Flow (Drop-offs - Pickups)":

        active_grid = d_grid - p_grid
        color_scale = "RdBu"
        midpoint = 0
        color_label = "Net Flow"

    elif metric_mode == "Pickups Only (Outflow)":

        active_grid = p_grid
        color_scale = "Reds"
        midpoint = None
        color_label = "Pickups"

    elif metric_mode == "Drop-offs Only (Inflow)":

        active_grid = d_grid
        color_scale = "Blues"
        midpoint = None
        color_label = "Drop-offs"

    else:

        total_activity = d_grid + p_grid

        active_grid = (
            (d_grid - p_grid)
            / total_activity.where(total_activity >= 10)
        ) * 100

        color_scale = "RdBu"
        midpoint = 0
        color_label = "Imbalance (%)"
        color_range = [-100, 100]
        value_format = ".1f"

    # RENDER HEATMAP

    fig_heat = px.imshow(
        active_grid,
        labels=dict(
            x="Hour of Day (0-23)",
            y="Day of Week",
            color=color_label
        ),
        x=list(range(24)),
        y=days_order,
        color_continuous_scale=color_scale,
        color_continuous_midpoint=midpoint,
        range_color=color_range,
        text_auto=(
            value_format
            if metric_mode == "Imbalance Percentage"
            else ".3s"
        ) if show_values else False,
        aspect="auto"
    ) #changed from text auto to this

    suffix = (
        "%" if metric_mode == "Imbalance Percentage"
        else ""
    )

    fig_heat.update_traces(
        textfont=dict(size=13),
        xgap=1,
        ygap=1,
        hovertemplate=(
            "Day: %{y}<br>"
            "Hour: %{x}:00<br>"
            + color_label + ": %{z:" + value_format + "}"
            + suffix +
            "<extra></extra>"
        )
    ) # added to preserve actual number counts when hovering over individual cells

    if metric_mode == "Imbalance Percentage" and show_values:

        fig_heat.update_traces(
            texttemplate="%{z:.1f}%"
        )

    fig_heat.update_layout(
        height=650,
        xaxis=dict(dtick=1, tickfont=dict(size=12)),
        yaxis=dict(tickfont=dict(size=14)),
        font=dict(size=14),
        margin=dict(l=10, r=10, t=20, b=10)
    ) #edited the size of layout but adjusting/increasing numbers

    st.plotly_chart(
        fig_heat,
        width="stretch",
        key="heat_viz"
    )

    if metric_mode == "Imbalance Percentage":

        st.caption(
            "Percentages are displayed only for cells with "
            "at least 10 recorded pickups and drop-offs combined."
        )

    # LOAD STATION-LEVEL ACTIVITY

    # station_activity already prepared above

    # COMPARATIVE STATION HEATMAP

    st.divider()

    st.subheader("Comparative Station Activity")

    st.caption(
        "Compare hourly activity across multiple stations "
        "to identify differences in demand and potential "
        "bike redistribution opportunities."
    )

    compare_col1, compare_col2 = st.columns(2)

    with compare_col1:

        compare_day = st.selectbox(
            "Day of Week",
            days_order,
            key="compare_day"
        )

    with compare_col2:

        compare_metric = st.selectbox(
            "Station Activity",
            [
                "Net Flow",
                "Pickups",
                "Drop-offs",
                "Imbalance (%)"
            ],
            key="compare_metric"
        )

    # Identify busiest stations for default selection

    top_stations = (
        station_activity.groupby("Station")["Total Activity"]
        .sum()
        .nlargest(3)
        .index.tolist()
    )

    selected_stations = st.multiselect(
        "Select Stations to Compare",
        options=sorted(station_activity["Station"].unique()),
        default=top_stations,
        max_selections=10,
        key="compare_stations"
    )

    if selected_stations:

        comparison_df = station_activity[
            (station_activity["Day"] == compare_day)
            & (
                station_activity["Station"]
                .isin(selected_stations)
            )
        ]

        comparison_grid = (
            comparison_df.pivot(
                index="Station",
                columns="Hour",
                values=compare_metric
            )
            .reindex(
                index=selected_stations,
                columns=range(24)
            )
        )

        if compare_metric != "Imbalance (%)":

            comparison_grid = comparison_grid.fillna(0)

        compare_range = None

        if compare_metric == "Pickups":

            compare_scale = "Reds"
            compare_midpoint = None

        elif compare_metric == "Drop-offs":

            compare_scale = "Blues"
            compare_midpoint = None

        else:

            compare_scale = "RdBu"
            compare_midpoint = 0

            if compare_metric == "Imbalance (%)":

                compare_range = [-100, 100]

        fig_compare = px.imshow(
            comparison_grid,
            labels=dict(
                x="Hour of Day",
                y="Station",
                color=compare_metric
            ),
            color_continuous_scale=compare_scale,
            color_continuous_midpoint=compare_midpoint,
            range_color=compare_range,
            aspect="auto"
        )

        compare_format = (
            ".1f" if compare_metric == "Imbalance (%)"
            else ",.0f"
        )

        compare_suffix = (
            "%" if compare_metric == "Imbalance (%)"
            else ""
        )

        fig_compare.update_traces(
            xgap=1,
            ygap=1,
            hovertemplate=(
                "Station: %{y}<br>"
                "Hour: %{x}:00<br>"
                + compare_metric + ": %{z:"
                + compare_format + "}"
                + compare_suffix +
                "<extra></extra>"
            )
        )

        fig_compare.update_layout(
            height=max(
                350,
                len(selected_stations) * 65 + 100
            ),
            xaxis=dict(dtick=1),
            font=dict(size=13),
            margin=dict(l=10, r=10, t=20, b=10)
        )

        st.plotly_chart(
            fig_compare,
            width="stretch",
            key="station_comparison"
        )

        if compare_metric == "Imbalance (%)":

            st.caption(
                "Blank cells represent fewer than 10 "
                "recorded pickups and drop-offs combined."
            )

    else:

        st.info(
            "Select at least one station to begin comparing."
        )

    # STATION REDISTRIBUTION PRIORITIES

    st.divider()

    st.subheader("Station Redistribution Priorities")

    st.caption(
        "Identify stations with the largest net losses "
        "and gains during a selected day and hour."
    )

    rank_col1, rank_col2, rank_col3 = st.columns(3)

    with rank_col1:

        rank_day = st.selectbox(
            "Select Day",
            days_order,
            key="rank_day"
        )

    with rank_col2:

        rank_hour = st.selectbox(
            "Select Hour",
            list(range(24)),
            format_func=lambda h: f"{h:02d}:00",
            key="rank_hour"
        )

    with rank_col3:

        top_n = st.slider(
            "Number of Stations",
            min_value=5,
            max_value=20,
            value=10,
            step=5,
            key="rank_top_n"
        )

    # Filter stations by selected day and hour

    rank_df = station_activity[
        (station_activity["Day"] == rank_day)
        & (station_activity["Hour"] == rank_hour)
    ]

    # Identify stations with largest losses and gains

    largest_losses = (
        rank_df[rank_df["Net Flow"] < 0]
        .nsmallest(top_n, "Net Flow")
    )

    largest_gains = (
        rank_df[rank_df["Net Flow"] > 0]
        .nlargest(top_n, "Net Flow")
    )

    loss_col, gain_col = st.columns(2)

    with loss_col:

        st.markdown("#### Largest Net Losses")

        if not largest_losses.empty:

            fig_losses = px.bar(
                largest_losses,
                x="Net Flow",
                y="Station",
                orientation="h",
                text="Net Flow",
                hover_data=[
                    "Pickups",
                    "Drop-offs",
                    "Total Activity",
                    "Imbalance (%)"
                ],
                color_discrete_sequence=["#B2182B"]
            )

            fig_losses.update_layout(
                height=max(450, top_n * 35 + 100),
                yaxis=dict(
                    autorange="reversed",
                    title=None
                ),
                xaxis_title="Net Bike Loss",
                margin=dict(l=10, r=10, t=20, b=10)
            )

            fig_losses.update_traces(
                textposition="auto"
            )

            st.plotly_chart(
                fig_losses,
                width="stretch",
                key="largest_losses"
            )

        else:

            st.info("No stations with net losses.")

    with gain_col:

        st.markdown("#### Largest Net Gains")

        if not largest_gains.empty:

            fig_gains = px.bar(
                largest_gains,
                x="Net Flow",
                y="Station",
                orientation="h",
                text="Net Flow",
                hover_data=[
                    "Pickups",
                    "Drop-offs",
                    "Total Activity",
                    "Imbalance (%)"
                ],
                color_discrete_sequence=["#2166AC"]
            )

            fig_gains.update_layout(
                height=max(450, top_n * 35 + 100),
                yaxis=dict(
                    autorange="reversed",
                    title=None
                ),
                xaxis_title="Net Bike Gain",
                margin=dict(l=10, r=10, t=20, b=10)
            )

            fig_gains.update_traces(
                textposition="auto"
            )

            st.plotly_chart(
                fig_gains,
                width="stretch",
                key="largest_gains"
            )

        else:

            st.info("No stations with net gains.")

    st.caption(
        "These rankings identify potential redistribution "
        "priorities based on recorded trip activity, not "
        "actual station inventory or docking capacity."
    )
# ==========================================================
# GLOBAL DASHBOARD FILTERS
# ==========================================================


st.sidebar.divider()
st.sidebar.header("Global Filters")


st.sidebar.caption(
   "These filters apply to all dashboard visualizations. Dates refer to trip starts; complete trips are retained."
)


# Date range filter
min_date = df["Started At"].min().date()
max_date = df["Started At"].max().date()


selected_dates = st.sidebar.date_input(
   "Select date range",
   value=(min_date, max_date),
   min_value=min_date,
   max_value=max_date,
   key="global_dates"
)


# Bike type filter
bike_types = sorted(
   df["Rideable Type"].dropna().unique()
)


selected_bikes = st.sidebar.multiselect(
   "Select bike type",
   options=bike_types,
   default=bike_types,
   key="global_bikes"
)


# Apply global filters once, retaining complete trips based on start time.
if isinstance(selected_dates, (tuple, list)) and len(selected_dates) == 2:
   start_date, end_date = selected_dates
else:
   st.info("Select both a start and end date.")
   st.stop()
mask = (df["Started At"] >= pd.Timestamp(start_date)) & (df["Started At"] < pd.Timestamp(end_date) + pd.Timedelta(days=1)) & df["Rideable Type"].isin(selected_bikes)
filtered_df = df if mask.all() else df.loc[mask]

# Display the number of rides after filtering
st.sidebar.divider()


st.sidebar.metric(
   "Filtered rides",
   f"{len(filtered_df):,}"
)


st.sidebar.caption(
   f"Original dataset: {len(df):,} rides"
)


# Prevent errors if no rides match the filters
if filtered_df.empty:
   st.warning("No rides match the selected filters.")
   st.stop()


section = st.sidebar.radio(
   "Dashboard section",
   ["Hourly Net Bike Flow", "Membership and Cost Analysis",
    "Station Flow Analysis", "Station Activity Heatmap", "All Visualizations"],
   index=2,
   key="dashboard_navigation"
)


sections = [
   ("Hourly Net Bike Flow", render_hourly),
   ("Membership and Cost Analysis", render_membership),
   ("Station Flow Analysis", render_station_flow),
   ("Station Activity Heatmap", render_heatmap),
]
for name, render in sections:
   if section in ("All Visualizations", name):
       render(filtered_df)
       st.divider()



