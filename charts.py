import io
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt


PALETTE = [
    "#4E79A7", "#F28E2B", "#E15759", "#76B7B2", "#59A14F",
    "#EDC948", "#B07AA1", "#FF9DA7", "#9C755F", "#BAB0AC",
]


def build_expenses_pie_chart(cat_totals: dict[str, float], title: str = "Расходы по категориям (текущий месяц)") -> io.BytesIO:
    labels = list(cat_totals.keys())
    values = list(cat_totals.values())
    total_sum = sum(values)

    # Объединяем мелкие категории (< 3%), чтобы подписи не наезжали друг на друга
    clean_labels, clean_values = [], []
    other_sum = 0.0
    for lbl, val in zip(labels, values):
        if len(labels) > 6 and (val / total_sum) < 0.03:
            other_sum += val
        else:
            clean_labels.append(lbl)
            clean_values.append(val)
    if other_sum > 0:
        clean_labels.append("Прочее (<3%)")
        clean_values.append(other_sum)

    fig, ax = plt.subplots(figsize=(8.5, 5.2), dpi=150)
    fig.patch.set_facecolor("#FFFFFF")

    wedges, _ = ax.pie(
        clean_values,
        startangle=140,
        colors=PALETTE[:len(clean_values)],
        wedgeprops={"width": 0.42, "edgecolor": "white", "linewidth": 2},
    )

    total_fmt = f"{int(round(total_sum)):,}".replace(",", " ")
    ax.text(
        0, 0, f"Всего:\n{total_fmt} ₽",
        ha="center", va="center", fontsize=13, fontweight="bold", color="#222222",
    )

    legend_labels = [
        f"{lbl} — {int(round(val)):,} ₽ ({val / total_sum * 100:.1f}%)".replace(",", " ")
        for lbl, val in zip(clean_labels, clean_values)
    ]
    ax.legend(
        wedges,
        legend_labels,
        loc="center left",
        bbox_to_anchor=(0.92, 0.5),
        frameon=False,
        fontsize=9.5,
    )

    ax.set_title(title, fontsize=13, fontweight="bold", pad=12, color="#1F2937")
    plt.tight_layout()

    buf = io.BytesIO()
    fig.savefig(buf, format="png", bbox_inches="tight")
    plt.close(fig)
    buf.seek(0)
    return buf


def build_budget_bar_chart(breakdown: list[dict], parse_fn) -> io.BytesIO:
    items = [
        (b["name"], parse_fn(b["monthly"]))
        for b in breakdown
        if not b["name"].lower().startswith("итого") and parse_fn(b["monthly"]) > 0
    ]
    items.sort(key=lambda x: x[1])

    names = [x[0] for x in items]
    values = [x[1] for x in items]

    fig, ax = plt.subplots(figsize=(8.5, 4.5), dpi=150)
    fig.patch.set_facecolor("#FFFFFF")
    ax.set_facecolor("#F9FAFB")

    bars = ax.barh(names, values, color=PALETTE[:len(names)], height=0.55)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["left"].set_color("#D1D5DB")
    ax.spines["bottom"].set_color("#D1D5DB")
    ax.xaxis.grid(True, linestyle="--", alpha=0.5, color="#D1D5DB")
    ax.set_axisbelow(True)

    max_val = max(values) if values else 1
    ax.set_xlim(0, max_val * 1.25)

    for bar, val in zip(bars, values):
        val_fmt = f"{int(round(val)):,} ₽".replace(",", " ")
        ax.text(
            val + max_val * 0.02,
            bar.get_y() + bar.get_height() / 2,
            val_fmt,
            va="center",
            ha="left",
            fontsize=9.5,
            fontweight="bold",
            color="#1F2937",
        )

    ax.set_title("Структура ежемесячных расходов и накоплений", fontsize=12.5, fontweight="bold", pad=12, color="#1F2937")
    plt.tight_layout()

    buf = io.BytesIO()
    fig.savefig(buf, format="png", bbox_inches="tight")
    plt.close(fig)
    buf.seek(0)
    return buf
