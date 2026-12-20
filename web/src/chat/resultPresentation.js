// Numeric alignment follows column semantics and all nonempty values, never position.
export function numericColumn(column, rows) {
  if (/(?:date|time|name|code|(?:^|_)id(?:$|_)|日期|名称|代码|标识)/i.test(column)) return false
  const values = rows.map((row) => row[column]).filter((v) => v !== null && v !== undefined && v !== '')
  return values.length > 0 && values.every((v) =>
    (typeof v === 'number' && Number.isFinite(v)) ||
    (typeof v === 'string' && /^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?$/i.test(v.trim())))
}
