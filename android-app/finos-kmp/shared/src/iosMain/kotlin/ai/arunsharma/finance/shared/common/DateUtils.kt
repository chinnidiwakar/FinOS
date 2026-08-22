package ai.arunsharma.finance.shared.common

import platform.Foundation.NSCalendar
import platform.Foundation.NSCalendarUnitMonth
import platform.Foundation.NSCalendarUnitYear
import platform.Foundation.NSDate

actual fun currentYearMonth(): String {
    val cal = NSCalendar.currentCalendar
    val comps = cal.components(NSCalendarUnitYear or NSCalendarUnitMonth, NSDate.date())
    val year = comps.year
    val month = comps.month
    return "$year-${month.toString().padStart(2, '0')}"
}
