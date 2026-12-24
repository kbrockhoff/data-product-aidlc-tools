// I1 envelope (User, read, Row): at most the rows of tables the principal's
// clearance allows.
@id("I1.row")
permit (principal, action, resource)
when { resource.table.classification <= principal.clearance };
