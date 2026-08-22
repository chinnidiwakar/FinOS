package ai.arunsharma.finance.shared.common

private val MONTHS = arrayOf("Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec")

/** "YYYY-MM-DD" → "01 Aug" */
fun shortDate(date: String): String {
    val p = date.split("-")
    if (p.size < 3) return date
    val m = p[1].toIntOrNull()?.let { MONTHS.getOrNull(it - 1) } ?: p[1]
    return "${p[2]} $m"
}

/** "YYYY-MM" → "Aug 2026" */
fun monthLabel(ym: String): String {
    val p = ym.split("-")
    if (p.size < 2) return ym
    val m = p[1].toIntOrNull()?.let { MONTHS.getOrNull(it - 1) } ?: p[1]
    return "$m ${p[0]}"
}

/** "YYYY-MM" → previous month "YYYY-MM" */
fun prevMonth(ym: String): String {
    val year = ym.take(4).toInt()
    val month = ym.takeLast(2).toInt()
    return if (month == 1) "${year - 1}-12"
    else "$year-${(month - 1).toString().padStart(2, '0')}"
}

/** "YYYY-MM" → next month "YYYY-MM" */
fun nextMonth(ym: String): String {
    val year = ym.take(4).toInt()
    val month = ym.takeLast(2).toInt()
    return if (month == 12) "${year + 1}-01"
    else "$year-${(month + 1).toString().padStart(2, '0')}"
}

/**
 * Epoch millis (UTC midnight, as returned by Compose Material3's DatePickerState) → "yyyy-MM-dd".
 * Howard Hinnant's public-domain civil_from_days algorithm — avoids pulling in kotlinx-datetime
 * for one date-picker conversion.
 */
fun isoDateFromEpochMillis(millis: Long): String {
    val z = millis.floorDiv(86_400_000L) + 719468L
    val era = z.floorDiv(146097L)
    val doe = z - era * 146097L
    val yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365
    val y = yoe + era * 400
    val doy = doe - (365 * yoe + yoe / 4 - yoe / 100)
    val mp = (5 * doy + 2) / 153
    val d = doy - (153 * mp + 2) / 5 + 1
    val m = if (mp < 10) mp + 3 else mp - 9
    val year = if (m <= 2) y + 1 else y
    return "$year-${m.toString().padStart(2, '0')}-${d.toString().padStart(2, '0')}"
}

/** "yyyy-MM-dd" → epoch millis (UTC midnight) — inverse of [isoDateFromEpochMillis]. */
fun epochMillisFromIsoDate(iso: String): Long {
    val p = iso.split("-")
    var y = p[0].toLong()
    val m = p[1].toLong()
    val d = p[2].toLong()
    if (m <= 2) y -= 1
    val era = (if (y >= 0) y else y - 399).floorDiv(400L)
    val yoe = y - era * 400
    val doy = (153 * (m + (if (m > 2) -3 else 9)) + 2) / 5 + d - 1
    val doe = yoe * 365 + yoe / 4 - yoe / 100 + doy
    val days = era * 146097 + doe - 719468
    return days * 86_400_000L
}
