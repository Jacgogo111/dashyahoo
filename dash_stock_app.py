import dash
from dash import html, dcc, Input, Output
import dash_bootstrap_components as dbc  # 匯入 Bootstrap 元件庫
import plotly.graph_objects as go
from plotly.subplots import make_subplots  # 🌟 新增：匯入 subplots 以支援雙子圖
import yfinance as yf
import pandas as pd
import numpy as np  # 🌟 新增：匯入 numpy 用於計算 OBV 與條件判斷
from datetime import datetime, timedelta

# 初始化 Dash 應用，並套用 Bootstrap 的 FLATLY 現代主題
app = dash.Dash(__name__, external_stylesheets=[dbc.themes.FLATLY])

# 🌟 部署必備：將底層的 Flask 實例暴露為 server 變數，供 Gunicorn 伺服器呼叫
server = app.server

# 網頁版面配置 (改用 Bootstrap 網格與卡片設計)
app.layout = dbc.Container([
    dbc.Row([
        dbc.Col(html.H1("📈 股市 K 線與均線分析系統", className="text-center my-4", style={'fontFamily': 'Microsoft JhengHei'}))
    ]),
    
    # 使用 Bootstrap 卡片 (Card) 讓控制面板更有質感
    dbc.Card([
        dbc.CardBody([
            dbc.Row([
                # 股票代號輸入區
                dbc.Col([
                    dbc.Label("股票代號：", className="fw-bold"),
                    dbc.Input(
                        id='stock-id-input', 
                        type='text', 
                        value='2330.TW', 
                        className="text-center",
                        debounce=True  # 設定為 True，按下 Enter 或失去焦點時才觸發 Callback
                    )
                ], md=4, sm=12, className="mb-3 mb-md-0"),
                
                # 獨立的起始日期 (使用 HTML5 原生美觀日期選擇器)
                dbc.Col([
                    dbc.Label("起始日期：", className="fw-bold"),
                    dbc.Input(id='start-date', type='date', value='2025-11-20')
                ], md=4, sm=12, className="mb-3 mb-md-0"),
                
                # 獨立的結束日期
                dbc.Col([
                    dbc.Label("結束日期：", className="fw-bold"),
                    dbc.Input(id='end-date', type='date', value='2026-05-22')
                ], md=4, sm=12)
            ], className="align-items-center")
        ])
    ], className="mb-4 shadow-sm"), # shadow-sm 增加淡淡的陰影質感
    
    # 互動式圖表容器
    dbc.Row([
        dbc.Col(dcc.Graph(id='stock-graph'))
    ])
], fluid=True, style={'padding': '20px', 'maxWidth': '1200px'})

# 設定 Callback：當股票代號或日期改變時，重新抓取資料並繪圖
@app.callback(
    Output('stock-graph', 'figure'),
    [Input('stock-id-input', 'value'),
     Input('start-date', 'value'),
     Input('end-date', 'value')]
)
def update_graph(stock_id, start_date, end_date):
    if not stock_id or not start_date or not end_date:
        return dash.no_update

    # 將字串格式的日期轉換為 datetime 物件
    start = datetime.strptime(start_date, '%Y-%m-%d')
    end = datetime.strptime(end_date, '%Y-%m-%d')

    # 為了計算 MA 與布林通道，資料抓取起始日需要提早 60 天
    fetch_start = start - timedelta(days=60)
    
    # 抓取 Yahoo Finance 資料
    data = yf.download(stock_id, start=fetch_start, end=end, auto_adjust=False)

    if data.empty:
        return go.Figure().update_layout(title=f"找不到 {stock_id} 的資料或該區間無資料", font=dict(family='Microsoft JhengHei'))

    # 展平欄位名稱 (應對 yfinance 新版 MultiIndex 格式)
    if isinstance(data.columns, pd.MultiIndex):
        data.columns = data.columns.get_level_values(0)

    # 1. 計算 5, 10, 20 日均線 (MA) 與 布林通道
    data["MA5"] = data["Close"].rolling(window=5).mean()
    data["MA10"] = data["Close"].rolling(window=10).mean()
    data["MA20"] = data["Close"].rolling(window=20).mean()

    data["20_STD"] = data["Close"].rolling(window=20).std()
    data["Upper"] = data["MA20"] + (data["20_STD"] * 2)
    data["Lower"] = data["MA20"] - (data["20_STD"] * 2)

    # 2. 計算 OBV 與成交量顏色
    direction = np.select(
        [
            data["Close"] > data["Close"].shift(1),
            data["Close"] < data["Close"].shift(1),
        ],
        [1, -1],
        default=0,
    )
    data["OBV"] = (direction * data["Volume"]).cumsum()

    conditions = [
        data["Close"] > data["Close"].shift(1),  # 漲 -> 紅
        data["Close"] < data["Close"].shift(1),  # 跌 -> 綠
    ]
    # 將顏色存入 DataFrame 中，以便後續裁切日期時能對齊
    data["Volume_Color"] = np.select(conditions, ["red", "green"], default="gray")

    # 3. 自動計算「非交易日」(用來當作節假日隱藏)
    all_days = pd.date_range(start=data.index.min(), end=data.index.max(), freq="D")
    trading_days = data.index
    smholiday = all_days.difference(trading_days)
    smholiday = [d.strftime("%Y-%m-%d") for d in smholiday if d.weekday() < 5]

    # 裁切回使用者真正選擇的日期區間
    data = data.loc[start:].copy()

    # ==========================================
    # 4. 創建雙子圖 (Row 1: 主圖, Row 2: 成交量與OBV)
    # ==========================================
    fig = make_subplots(
        rows=2,
        cols=1,
        shared_xaxes=True,
        vertical_spacing=0.05,
        row_width=[1, 4],  # Row 2 佔 1 份，Row 1 佔 4 份
        specs=[[{"secondary_y": False}], [{"secondary_y": True}]],  # Row 2 開啟雙 Y 軸
    )

    # --- Row 1: 主圖 (K線 + 均線 + 布林通道) ---
    fig.add_trace(
        go.Candlestick(
            x=data.index, open=data["Open"], high=data["High"],
            low=data["Low"], close=data["Close"], name="K線",
            increasing_line_color="red", decreasing_line_color="green",
        ),
        row=1, col=1,
    )
    fig.add_trace(go.Scatter(x=data.index, y=data["MA5"], mode="lines", name="5日均線", line=dict(color="cyan", width=1)), row=1, col=1)
    fig.add_trace(go.Scatter(x=data.index, y=data["MA10"], mode="lines", name="10日均線", line=dict(color="purple", width=1)), row=1, col=1)
    fig.add_trace(go.Scatter(x=data.index, y=data["MA20"], mode="lines", name="20日均線", line=dict(color="orange", width=1)), row=1, col=1)
    fig.add_trace(go.Scatter(x=data.index, y=data["Upper"], mode="lines", name="布林上軌", line=dict(color="rgba(0, 0, 0, 0.4)", width=1, dash="dashdot")), row=1, col=1)
    fig.add_trace(go.Scatter(x=data.index, y=data["Lower"], mode="lines", name="布林下軌", line=dict(color="rgba(0, 0, 0, 0.4)", width=1, dash="dash")), row=1, col=1)

    # --- Row 2: 副圖 (成交量柱狀圖 + OBV折線圖) ---
    fig.add_trace(
        go.Bar(
            x=data.index, y=data["Volume"], name="成交量",
            marker_color=data["Volume_Color"], opacity=0.7,
        ),
        row=2, col=1, secondary_y=False,
    )

    fig.add_trace(
        go.Scatter(
            x=data.index, y=data["OBV"], mode="lines", name="OBV",
            line=dict(color="blue", width=1.5),
        ),
        row=2, col=1, secondary_y=True,
    )

    # ==========================================
    # 5. 設定 Layout 與 X 軸控制
    # ==========================================
    fig.update_layout(
        height=600,
        template='plotly_white',
        title={
            'text': f"{stock_id} 股市分析：K線、均線、布林通道與 OBV ({start.strftime('%Y-%m-%d')} ~ {end.strftime('%Y-%m-%d')})",
            'y': 0.95, 'x': 0.5, 'xanchor': 'center', 'yanchor': 'top',
            'font': dict(size=20, family='Microsoft JhengHei')
        },
        yaxis_title="股票價格 (TWD)",
        yaxis2_title="成交量",
        yaxis3_title="OBV", # 因為 secondary_y=True 開在第二行，Plotly 會將其分配給 yaxis3
        hovermode="x unified",
        xaxis_rangeslider_visible=False,
        # 套用隱藏非交易日到上方主圖
        xaxis=dict(
            rangebreaks=[dict(bounds=["sat", "mon"]), dict(values=smholiday)]
        ),
        # 套用設定至下方副圖
        xaxis2=dict(
            title="日期",
            rangebreaks=[dict(bounds=["sat", "mon"]), dict(values=smholiday)],
            rangeslider=dict(
                visible=True, bgcolor="rgba(0,0,0,0)", thickness=0.03,
                yaxis=dict(rangemode='fixed', range=[-5, 5])
            ),
            rangeselector=dict(
                buttons=[
                    dict(count=1, label="1m", step="month", stepmode="backward"),
                    dict(count=6, label="6m", step="month", stepmode="backward"),
                    dict(count=1, label="YTD", step="year", stepmode="todate"),
                    dict(count=1, label="1y", step="year", stepmode="backward"),
                    dict(step="all"),
                ]
            )
        ),
        font=dict(family='Microsoft JhengHei')
    )

    return fig

# 啟動 Server
if __name__ == '__main__':
    app.run(use_reloader=False, debug=True, port=5003)