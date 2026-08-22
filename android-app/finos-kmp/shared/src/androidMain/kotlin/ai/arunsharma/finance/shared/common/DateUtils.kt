package ai.arunsharma.finance.shared.common

import java.util.Calendar

actual fun currentYearMonth(): String {
    val cal = Calendar.getInstance()
    val year = cal.get(Calendar.YEAR)
    val month = cal.get(Calendar.MONTH) + 1
    return "$year-${month.toString().padStart(2, '0')}"
}
