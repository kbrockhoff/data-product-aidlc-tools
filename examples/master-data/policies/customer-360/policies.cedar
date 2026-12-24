// Fine-grained access policy for the Customer 360 tables. Every rule has an
// @id, which findings and generated grants point back to.

// C1 - Readers see the tables, columns and rows their clearance allows.
@id("C1.table")
permit (principal, action in [Action::"read", Action::"describe"], resource is Table)
when { resource.classification <= principal.clearance };

@id("C1.column")
permit (principal, action in [Action::"read", Action::"describe"], resource is Column)
when { resource.classification <= principal.clearance };

@id("C1.row")
permit (principal, action == Action::"read", resource is Row)
when { resource.table.classification <= principal.clearance };

// C2 - Rows of a region-filtered table only for the reader's billing regions.
@id("C2")
forbid (principal, action == Action::"read", resource is Row)
when { resource.table has row_region_column }
unless {
  principal.regions.contains(Region::"ALL") ||
  principal.regions.contains(resource.region)
};

// Writes come from the product's own pipeline, outside this policy. Default
// deny covers them for every contract role (invariant I2).
