// I1 envelope (User, read or describe, Table): at most the tables the
// principal's clearance allows.
@id("I1.table")
permit (principal, action, resource)
when { resource.classification <= principal.clearance };
